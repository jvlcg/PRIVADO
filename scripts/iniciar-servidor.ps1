<#
.SYNOPSIS
  Servidor unico com TODOS os modelos de chat e embeddings baixados (modo roteador do llama-server).
  Escolha o modelo no menu do chat (http://127.0.0.1:8080) ou pelo campo "model" da API.
  O servidor carrega o modelo pedido na hora e descarrega o mais antigo quando passa do limite.
  Depois de 15 minutos sem uso, o modelo sai da memoria sozinho e volta na proxima pergunta.
.EXAMPLE
  .\iniciar-servidor.ps1                 # ate 2 modelos carregados ao mesmo tempo
  .\iniciar-servidor.ps1 -Carregados 1   # so um por vez (mais VRAM para cada um)
  .\iniciar-servidor.ps1 -DormirMinutos 0  # nunca tira o modelo da memoria por inatividade
  .\iniciar-servidor.ps1 -Rede           # libera para outros aparelhos da sua rede
.NOTES
  O servidor pede uma chave de acesso (catalogo\chave-api.txt, criada na primeira vez). Sem ela,
  qualquer site aberto no navegador poderia mandar o PC rodar modelos escondido. O chat do navegador
  pede a chave uma vez (ela vai copiada para a area de transferencia: cole com Ctrl+V).
  Clientes (VS Code/Continue, Cline, Open WebUI, Aider): base URL http://127.0.0.1:8080/v1,
  chave de API = o texto de catalogo\chave-api.txt, modelo = id do catalogo (ex.: ornith-1.5-35b-a3b)
  ou o nome de um papel (ex.: studio-agente, rapida). O Estudio tem uma chave so dele: chave-estudio.ps1.
  -SemChave desliga a chave (nao recomendado). -SemAgente tira as ferramentas do cofre (MCP) do chat.
#>
param(
    [int]$Porta = 8080,
    [int]$Carregados = 2,
    [int]$DormirMinutos = 15,
    [switch]$Rede,
    [switch]$SemNavegador,
    [switch]$IncluirGigantes,
    [switch]$SemChave,
    [switch]$SemAgente
)
. "$PSScriptRoot\comum.ps1"
Bloquear-SeModoJogo 'o servidor de modelos'

$cat = Ler-Catalogo
$estado = Ler-Estado
$exe = Achar-Exe 'llama.cpp' 'llama-server.exe'

# Gera o arquivo de presets a partir do catalogo (so modelos ja baixados).
$ini = New-Object System.Collections.Generic.List[string]
$ini.Add('; Gerado por iniciar-servidor.ps1 a partir de catalogo\modelos.json. Nao edite: rode o script de novo.')
$ini.Add('version = 1')
$ini.Add('')
$ini.Add('[*]')
$ini.Add('fit = on')
# Atencao rapida e cache de prompt maior na RAM (64 GB): perguntas que repetem o inicio (conselho, perguntar
# com fonte) nao reprocessam o que ja foi lido.
$ini.Add('flash-attn = on')
$ini.Add('cache-ram = 16384')
# Modelo parado libera a placa de video e a memoria; a proxima pergunta o carrega de novo.
if ($DormirMinutos -gt 0) { $ini.Add("sleep-idle-seconds = $($DormirMinutos * 60)") }
$ini.Add('')
$incluidos = @()
$escondidos = @()
# Modelos maiores que RAM + VRAM leriam do disco a cada palavra e travariam o PC: ficam de fora por padrao.
$memoriaGB = [math]::Round(((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB) + 12)
# Entram os modelos a baixar, os de algum papel (um modelo so em observacao vira titular ao ser trocado) e os
# candidatos em teste ("teste": true no catalogo: baixados para medir, pedidos pelo id, fora dos papeis); os
# aposentados (trocados e guardados para apagar) ficam de fora.
$dosPapeis = Modelos-DosPapeis
# O nome de cada papel vale como "model" na API (apelido): outros programas pedem "studio-agente" e o servidor
# entrega o modelo que faz esse papel agora. Depois de trocar o modelo de um papel, feche e ligue o servidor.
$apelidos = @{}
foreach ($p in @(Ler-Papeis | Where-Object { $_.motor -eq 'llama.cpp' -and $_.modelo -and $_.id -match '^[a-z0-9-]+$' })) {
    $apelidos[[string]$p.modelo] = @($apelidos[[string]$p.modelo]) + @([string]$p.id) | Where-Object { $_ }
}
$aposentados = @($estado.aposentados)
# Converte "--embedding --pooling last" em linhas do INI.
function Linhas-DosArgs([string]$texto) {
    $linhas = @()
    $tokens = @($texto -split '\s+' | Where-Object { $_ })
    for ($i = 0; $i -lt $tokens.Count; $i++) {
        $chave = $tokens[$i].TrimStart('-')
        if ($i + 1 -lt $tokens.Count -and -not $tokens[$i + 1].StartsWith('-')) { $linhas += "$chave = $($tokens[$i + 1])"; $i++ }
        else { $linhas += "$chave = true" }
    }
    return $linhas
}
# Quanto o proprio motor diz que ve livre na placa, em MiB (linha "CUDA0: ... (12281 MiB, 11106 MiB free)"). So serve para
# imitar uma placa menor nos jeitos em teste: e contra este numero que o motor faz a conta, e nao contra o do nvidia-smi.
# Ele cai quando outro programa ocupa muito (com o 12B carregado, de 11.106 para uns 8.600), e a margem fica fixa no arquivo:
# lida com a placa em uso, a placa imitada sairia maior quando o outro fechasse. Por isso so vale com a placa livre, 88%
# do total ou mais; tres tentativas, e depois zero. O medir.py le o numero na hora de abrir, com a placa reservada.
function Livre-QueOMotorVe([string]$motor) {
    $ErrorActionPreference = 'Continue'
    foreach ($vez in 1..3) {
        try { $lista = (& $motor --list-devices 2>$null | Out-String) } catch { return 0 }
        if ($lista -notmatch '\((\d+) MiB, (\d+) MiB free\)') { return 0 }
        if ([int]$Matches[2] -ge 0.88 * [int]$Matches[1]) { return [int]$Matches[2] }
        if ($vez -lt 3) { Start-Sleep -Seconds 2 }
    }
    return 0
}
$livreDaPlaca = $null   # so pergunto ao motor se o catalogo tiver jeito com placa imitada
$semJeito = @()
foreach ($m in @($cat.modelos | Where-Object { ($_.status -eq 'baixar' -or $dosPapeis -contains $_.id -or $_.teste -eq $true) -and $_.motor -eq 'llama.cpp' })) {
    if (-not ($estado.modelos.Contains($m.id) -and $estado.modelos[$m.id].completo) -or $aposentados -contains $m.id) { continue }
    if (-not $IncluirGigantes -and [double]$m.tamanho_gb -gt ($memoriaGB - 8)) { $escondidos += $m.id; continue }
    $arqs = @(Arquivos-Em-Uso $m | ForEach-Object { Caminho-Destino $m $_ })
    $modelo = $arqs | Where-Object { (Split-Path $_ -Leaf) -notmatch '^(mmproj|mtp-)' -and $_ -match '\.gguf$' } | Select-Object -First 1
    $mmproj = $arqs | Where-Object { (Split-Path $_ -Leaf) -match '^mmproj' } | Select-Object -First 1
    $mtp = $arqs | Where-Object { (Split-Path $_ -Leaf) -match '^mtp-' -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
    $ini.Add("[$($m.id)]")
    $ini.Add("model = $modelo")
    if ($apelidos.ContainsKey($m.id)) { $ini.Add("alias = $(@($apelidos[$m.id]) -join ',')") }
    # "visao": false no catalogo deixa a parte de imagem de fora: sobra memoria na placa para o texto.
    if ($mmproj -and $m.visao -ne $false) { $ini.Add("mmproj = $mmproj") }
    # Cabeca MTP: preve varios tokens de uma vez (medido: Qwen3.8 27B +76%, Gemma 4 26B +21%).
    if ($mtp) { $ini.Add('spec-type = draft-mtp'); $ini.Add("spec-draft-model = $mtp") }
    if ($m.contexto) { $ini.Add("c = $($m.contexto)") }
    # Memoria da conversa (KV) em 8 bits: metade do espaco na placa, perda desprezivel. Os de busca ficam em 16 bits.
    if ($m.tipo -ne 'embeddings') { $ini.Add('cache-type-k = q8_0'); $ini.Add('cache-type-v = q8_0') }
    foreach ($l in @(Linhas-DosArgs ([string]$m.args))) { $ini.Add($l) }
    $ini.Add('')
    $incluidos += $m.id
    # Jeitos em teste ("jeitos_em_teste" no catalogo): o mesmo modelo servido de outro jeito, com id proprio, para quem
    # quiser medi-lo. So no processador, ou como numa placa menor. Pedido do Estudio em 29/12/2026. Sem apelido de papel
    # e sem cabeca MTP. O Python (papeis.jeitos_em_teste) recusa o que esta mal escrito, e um teste confere o catalogo.
    foreach ($j in @($m.jeitos_em_teste)) {
        if (-not $j -or [string]$j.id -cnotmatch '^[a-z0-9][a-z0-9.-]{2,63}$') { continue }
        $linhas = @("[$($j.id)]", "model = $modelo")
        if ($mmproj -and $m.visao -ne $false) { $linhas += "mmproj = $mmproj" }
        $ctxJeito = [int]$j.contexto
        if ($ctxJeito -le 0) { $ctxJeito = [int]$m.contexto }
        if ($ctxJeito -gt 0) { $linhas += "c = $ctxJeito" }
        if ($m.tipo -ne 'embeddings') { $linhas += @('cache-type-k = q8_0', 'cache-type-v = q8_0') }
        $linhas += @(Linhas-DosArgs ([string]$m.args))
        if ($j.jeito -eq 'processador') { $linhas += 'device = none' }
        elseif ($j.jeito -eq 'cuda' -and [int]$j.limite_vram_mb -gt 0) {
            # Como numa placa de N MB: o motor deixa livre o que uma placa menor nao teria. A mesma conta do medir.py:
            # sobram N - 600 (tela do Windows) - 1024 (a folga padrao do llama.cpp) para o modelo. Com "ocupado_mb",
            # parte da placa imitada esta com outro programa (o render do Estudio, por exemplo) e sobra menos ainda.
            # Peca este jeito sem outro modelo na memoria: com ele, o motor ve menos livre e poe menos camadas na placa.
            if ($null -eq $livreDaPlaca) { $livreDaPlaca = Livre-QueOMotorVe $exe }
            $margem = $livreDaPlaca - ([int]$j.limite_vram_mb - 1624 - [int]$j.ocupado_mb)
            if ($livreDaPlaca -le 0 -or $margem -lt 1024) { $semJeito += [string]$j.id; continue }
            $linhas += @('fit = on', "fit-target = $margem")
        }
        elseif ($j.jeito -ne 'cuda') { continue }
        foreach ($l in $linhas) { $ini.Add($l) }
        $ini.Add('')
        $incluidos += [string]$j.id
    }
}
if ($incluidos.Count -eq 0) { throw 'Nenhum modelo de chat baixado ainda. Rode: .\baixar-modelo.ps1 -Id gemma-4-12b' }
$arqIni = Join-Path $PastaCatalogo 'llama-presets.ini'
[IO.File]::WriteAllLines($arqIni, $ini, (New-Object Text.UTF8Encoding $false))

$ip = '127.0.0.1'
if ($Rede) { $ip = '0.0.0.0' }
$url = "http://127.0.0.1:$Porta"
if (-not $SemNavegador) {
    $espera = "for (`$i = 0; `$i -lt 300; `$i++) { try { Invoke-WebRequest -UseBasicParsing '$url/health' -TimeoutSec 2 | Out-Null; Start-Process '$url'; break } catch { Start-Sleep -Seconds 1 } }"
    $enc = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($espera))
    Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoProfile -EncodedCommand $enc"
}

Titulo 'Servidor de modelos (modo roteador)'
Info "Modelos: $($incluidos -join ', ')"
if ($escondidos.Count -gt 0) { Info "Grandes demais para este PC (use -IncluirGigantes): $($escondidos -join ', ')" }
if ($semJeito.Count -gt 0) { Info "Jeitos em teste de fora (a placa esta em uso agora, e nao da para imitar uma menor): $($semJeito -join ', ')" }
Info "Chat:    $url"
Info "API:     $url/v1   (campo model = um dos ids acima)"
Info "Ate $Carregados modelo(s) carregados ao mesmo tempo. Para parar: Ctrl+C."
if ($DormirMinutos -gt 0) { Info "Modelo sem uso por $DormirMinutos min sai da memoria sozinho." }
Mostrar-Estimativa 'chat' "$(Texto-Estimativa 'chat'); parado, so o PC ligado ($(Texto-Estimativa 'pc-ligado'))"
# --cors-origins localhost e a chave: um site aberto no navegador nao consegue usar os modelos escondido.
$argumentos = @('--models-preset', $arqIni, '--models-max', "$Carregados", '--host', $ip, '--port', "$Porta", '--cors-origins', 'localhost')
# Folga de 1 GB: antes de faltar memoria na placa (o ComfyUI ou um jogo aberto tambem usam), o roteador
# descarrega o modelo menos usado em vez de travar. So existe a partir da build b12000 (novembro de 2026).
$ajuda = (& $exe --help 2>&1 | Out-String)
if ($ajuda.Contains('--models-memory-margin')) { $argumentos += @('--models-memory-margin', '1024') }
# Registro em arquivo, um por partida (logs\servidor-de-modelos-AAAA-MM-DD_HHMMSS.log). A janela so guarda as
# ultimas 3.000 linhas: com o arquivo, uma queda de madrugada deixa rastro. Na verbosidade padrao o servidor
# registra tempos e avisos, nunca a chave. O texto dos pedidos so aparece quando o pedido chega malfeito: a mensagem
# de erro copia um trecho do JSON quebrado ou do esquema invalido (medido em 26/12/2026).
if ($ajuda.Contains('--log-file')) {
    New-Item -ItemType Directory -Force -Path $PastaLogs | Out-Null
    $arqLog = Join-Path $PastaLogs ("servidor-de-modelos-{0}.log" -f (Get-Date -Format 'yyyy-MM-dd_HHmmss'))
    $argumentos += @('--log-file', $arqLog, '--log-colors', 'off')   # sem cores: o arquivo abre limpo no Bloco de Notas
    Info "Registro: $(Caminho-Relativo $arqLog)"
}
# Agente do Cofre: as bibliotecas offline viram ferramentas (MCP) que o chat e os agentes podem chamar.
# So a biblioteca padrao do Python, entao basta o Python do cofre; nada de shell nem escrita em arquivos.
$python = Get-ChildItem -LiteralPath (Join-Path $PastaMotores 'python') -Filter 'python.exe' -Recurse -ErrorAction SilentlyContinue |
    Where-Object { $_.DirectoryName -match 'cpython-3\.1[2-9]' } | Select-Object -First 1
if (-not $SemAgente -and $python) {
    $arqMcp = Join-Path $PastaCatalogo 'mcp-servidores.json'
    $mcp = [ordered]@{ mcpServers = [ordered]@{ cofre = [ordered]@{
        command = $python.FullName; args = @((Join-Path $Raiz 'dev\ferramentas\cofre_mcp.py')); timeout_ms = 30000 } } }
    [IO.File]::WriteAllText($arqMcp, ($mcp | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
    $argumentos += @('--mcp-servers-config', $arqMcp)
    Info 'Agente:  ferramentas do cofre no chat (buscar e ler as bibliotecas, trechos com fonte, respostas guardadas)'
}
if (-not $SemChave) {
    $chaveApi = Chave-Api
    # A chave principal e, se existir, a do Estudio (chave-estudio.ps1): cada uma numa linha.
    $arqChaves = Chaves-Servidor
    $argumentos += @('--api-key-file', $arqChaves)
    # Cada modelo aberto escuta tambem numa porta propria, sorteada, e ela atende sem a chave. Passar a chave para la, pela
    # variavel LLAMA_ARG_API_KEY_FILE, faz o botao Parar da pagina do chat deixar de parar o modelo: o servidor repassa o Parar
    # sem a chave, e o modelo recusa (medido em 27/12/2026, no b12138 e no b13604). O contrato declara o limite: portas_dos_modelos.
    Info "Chave:   $chaveApi   (o chat pede uma vez; outros programas: campo API key)"
    if (-not $SemNavegador) { try { Set-Clipboard -Value $chaveApi; Info '         ja copiada: cole com Ctrl+V quando o chat pedir.' } catch {} }
}
Write-Host ''
Executar-Nativo $exe $argumentos
