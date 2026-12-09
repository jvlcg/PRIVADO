<#
  Simulado sem internet, automatico: confere se o cofre se vira sozinho com a internet DESLIGADA DE FATO.

  Antes: tire o cabo de rede ou desligue o Wi-Fi (o script confere e para se ainda houver internet).
  Testa, em ordem: a Central, a biblioteca (busca em portugues e em ingles), uma resposta rapida, uma chamada de
  ferramenta (tool calling), uma pergunta com fonte citando a biblioteca, a voz (Piper) e a transcricao (Whisper)
  do audio que a voz gerou. Liga o que precisar e, no fim, fecha so o que ele mesmo ligou.
  O resultado vai para logs\simulados.csv (a saude do cofre na Central fica em dia) e o detalhe para
  logs\simulado-offline-AAAA-MM-DD_HHmm.txt.

  Uso:  .\simulado-offline.ps1            # com a internet desligada
        .\simulado-offline.ps1 -Ensaio    # com internet: so para conferir o roteiro; nao conta como simulado
#>
param([switch]$Ensaio)
. "$PSScriptRoot\comum.ps1"
$ErrorActionPreference = 'Continue'
Bloquear-SeModoJogo 'o simulado sem internet'

$quando = Get-Date
$arqLog = Join-Path $PastaLogs ("simulado-offline-{0}.txt" -f $quando.ToString('yyyy-MM-dd_HHmm'))
New-Item -ItemType Directory -Force -Path $PastaLogs | Out-Null
$resultados = New-Object Collections.ArrayList
function Anotar([string]$id, [bool]$ok, [string]$texto) {
    [void]$resultados.Add([pscustomobject]@{ id = $id; ok = $ok; texto = $texto })
    if ($ok) { Ok "$id`: $texto" } else { Aviso "$id`: $texto" }
    Add-Content -LiteralPath $arqLog -Encoding UTF8 -Value ("{0} {1,-12} {2}" -f $(if ($ok) { '[ok]' } else { '[!] ' }), $id, $texto)
}
function No-Ar([string]$url) { try { return (Invoke-WebRequest -UseBasicParsing $url -TimeoutSec 3).StatusCode -lt 500 } catch { return [bool]$_.Exception.Response } }
function Esperar([string]$url, [int]$segundos) {
    $fim = (Get-Date).AddSeconds($segundos)
    while ((Get-Date) -lt $fim) { if (No-Ar $url) { return $true }; Start-Sleep -Seconds 2 }
    return $false
}
function Ligar([string]$script) {
    Start-Process powershell -WindowStyle Minimized -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot $script), '-SemNavegador'
}

Titulo 'Simulado sem internet'
Mostrar-Estimativa 'simulado-offline' (Texto-Custo (170 * 300 / 3600))
Add-Content -LiteralPath $arqLog -Encoding UTF8 -Value "Simulado sem internet, $($quando.ToString('dd/MM/yyyy HH:mm'))$(if ($Ensaio) { ' (ENSAIO, com internet)' })"

# 1. A internet esta mesmo desligada? (DNS e uma conexao direta por IP, sem nome)
$dns = $false; try { [void][Net.Dns]::GetHostAddresses('huggingface.co'); $dns = $true } catch {}
$tcp = $false; try { $c = New-Object Net.Sockets.TcpClient; $tcp = $c.ConnectAsync('1.1.1.1', 443).Wait(3000); $c.Dispose() } catch {}
$offline = -not $dns -and -not $tcp
Anotar 'internet' ($offline -or $Ensaio) $(if ($offline) { 'desligada de fato (sem DNS e sem conexao a 1.1.1.1)' } else { "AINDA HA INTERNET (DNS: $dns, conexao: $tcp)" })
if (-not $offline -and -not $Ensaio) {
    Aviso 'Desligue a internet (cabo ou Wi-Fi) e rode de novo. Para so conferir o roteiro com internet: -Ensaio'
    exit 2
}

# 2. Central, biblioteca e servidor de modelos (liga o que estiver desligado)
$antes = @{ central = No-Ar 'http://127.0.0.1:8070/health'; biblioteca = No-Ar 'http://127.0.0.1:8081/'; chat = No-Ar 'http://127.0.0.1:8080/health' }
if (-not $antes.central) { Ligar 'central.ps1' }
if (-not $antes.biblioteca) { Ligar 'iniciar-biblioteca.ps1' }
if (-not $antes.chat) { Ligar 'iniciar-servidor.ps1' }
Anotar 'central' (Esperar 'http://127.0.0.1:8070/health' 90) 'Central respondeu em 127.0.0.1:8070'

$okBib = Esperar 'http://127.0.0.1:8081/' 120
# A busca do proprio cofre (sem IA): o /search direto por idioma recusa o grupo que tem o pt.stackoverflow (eng,por).
$achou = @{}
foreach ($par in @(@('pt', 'purificar agua'), @('en', 'water purification'))) {
    $o = & (Join-Path $PSScriptRoot 'perguntar.ps1') $par[1] -Modo buscar 2>&1 | Out-String
    $achou[$par[0]] = ([regex]::Matches($o, '127\.0\.0\.1:8081/content')).Count
}
Anotar 'biblioteca' ($okBib -and $achou['pt'] -gt 0 -and $achou['en'] -gt 0) "busca sem IA: $($achou['pt']) artigos para a pergunta em portugues, $($achou['en']) em ingles"

$okChat = Esperar 'http://127.0.0.1:8080/health' 240
$cab = @{ Authorization = "Bearer $(Chave-Api)" }
$rapido = Modelo-DoPapel 'rapida' 'gemma-4-12b-qat'
try {
    $corpo = @{ model = $rapido; messages = @(@{ role = 'user'; content = 'Em uma frase: por que ferver a agua antes de beber?' }); max_tokens = 500 } | ConvertTo-Json -Depth 6
    $t0 = Get-Date
    $r = Invoke-RestMethod -Method Post 'http://127.0.0.1:8080/v1/chat/completions' -Headers $cab -ContentType 'application/json; charset=utf-8' -TimeoutSec 300 -Body ([Text.Encoding]::UTF8.GetBytes($corpo))
    $txt = ([string]$r.choices[0].message.content).Trim()
    if (-not $txt) { $txt = ([string]$r.choices[0].message.reasoning_content).Trim() }   # modelo que pensa antes: o texto vem no raciocinio
    Anotar 'resposta' ($okChat -and [bool]$txt) ("{0} respondeu em {1:N0} s" -f $rapido, ((Get-Date) - $t0).TotalSeconds)
} catch { Anotar 'resposta' $false "sem resposta: $($_.Exception.Message)" }

try {
    $ferr = @(@{ type = 'function'; function = @{ name = 'obter_clima'; description = 'Clima atual de uma cidade.'; parameters = @{ type = 'object'; properties = @{ cidade = @{ type = 'string' } }; required = @('cidade') } } })
    $corpo = @{ model = $rapido; messages = @(@{ role = 'user'; content = 'Use a ferramenta: como esta o clima em Goiania?' }); tools = $ferr; tool_choice = 'auto'; max_tokens = 200 } | ConvertTo-Json -Depth 12
    $r = Invoke-RestMethod -Method Post 'http://127.0.0.1:8080/v1/chat/completions' -Headers $cab -ContentType 'application/json; charset=utf-8' -TimeoutSec 300 -Body ([Text.Encoding]::UTF8.GetBytes($corpo))
    $ch = @($r.choices[0].message.tool_calls)
    Anotar 'ferramentas' ($ch.Count -ge 1 -and $ch[0].function.name -eq 'obter_clima') "$($ch.Count) chamada(s): $(($ch | ForEach-Object { $_.function.name + $_.function.arguments }) -join ' ')"
} catch { Anotar 'ferramentas' $false "erro: $($_.Exception.Message)" }

# 3. Pergunta com fonte (a IA le a biblioteca e cita)
$saida = & (Join-Path $PSScriptRoot 'perguntar.ps1') 'Como purificar agua da chuva para beber?' -Modo fonte -DeNovo 2>&1 | Out-String
Anotar 'fonte' ($saida -match '\[1\]') $(if ($saida -match '\[1\]') { 'resposta citando a biblioteca ([1], [2]...)' } else { 'sem citacoes (veja o log): ' + ($saida.Trim() -split "`n" | Select-Object -Last 1) })

# 4. Voz e transcricao: o Piper fala uma frase e o Whisper a transcreve de volta
$wav = Join-Path $Raiz ("dev\audio-gerado\simulado-{0}.wav" -f $quando.ToString('yyyyMMdd-HHmmss'))
& (Join-Path $PSScriptRoot 'falar.ps1') 'O cofre funciona sem internet.' -Saida $wav *> $null
$temVoz = (Test-Path -LiteralPath $wav) -and (Get-Item -LiteralPath $wav).Length -gt 1000
Anotar 'voz' $temVoz $(if ($temVoz) { 'Piper gerou o audio' } else { 'o Piper nao gerou o audio' })
if ($temVoz) {
    & (Join-Path $PSScriptRoot 'transcrever.ps1') -Audio $wav *> $null
    $txt = [IO.Path]::ChangeExtension($wav, '.txt')
    $lido = if (Test-Path -LiteralPath $txt) { (Get-Content -LiteralPath $txt -Raw -Encoding UTF8).Trim() } else { '' }
    Anotar 'transcricao' ($lido -match '(?i)cofre|internet') "Whisper leu: $lido"
} else { Anotar 'transcricao' $false 'sem audio para transcrever' }

# 5. Fecha so o que o simulado ligou
if (-not ($antes.chat -or $antes.biblioteca)) { & (Join-Path $PSScriptRoot 'parar-tudo.ps1') *> $null; Info 'Servidor de modelos e biblioteca fechados de novo.' }

$feitos = @($resultados | Where-Object { $_.ok -and $_.id -ne 'internet' })
$total = @($resultados | Where-Object { $_.id -ne 'internet' }).Count
Titulo 'Resultado'
Info "$($feitos.Count) de $total testes passaram sem internet. Detalhe: $(Caminho-Relativo $arqLog)"
if (-not $Ensaio) {
    $csv = Join-Path $PastaLogs 'simulados.csv'
    if (-not (Test-Path -LiteralPath $csv)) { Add-Content -LiteralPath $csv -Encoding UTF8 -Value 'data;feitos;total;tarefas' }
    Add-Content -LiteralPath $csv -Encoding UTF8 -Value ("{0};{1};{2};{3}" -f $quando.ToString('s'), $feitos.Count, $total, (($feitos | ForEach-Object { "auto-$($_.id)" }) -join ','))
    Ok 'Anotado em logs\simulados.csv: a saude do cofre mostra o simulado em dia.'
} else { Info 'Ensaio: nao anotado como simulado.' }
Info 'Pode religar a internet.'
Mostrar-GastoFinal 'simulado-offline' $quando
