<#
  Testa se um modelo do llama.cpp chama ferramentas (tool calling, formato OpenAI): liga o modelo numa porta so dele,
  faz UMA pergunta que pede duas ferramentas simples e confere se as chamadas voltam com o nome e os argumentos certos.
  O resultado fica em logs\teste-ferramentas.csv.

  Uso:  .\testar-ferramentas.ps1                         # os modelos dos papeis principal, rapida, segunda-opiniao e studio-agente
        .\testar-ferramentas.ps1 -Modelo gpt-oss-20b,gemma-4-12b-qat
#>
param([string[]]$Modelo, [int]$Porta = 8098)
. "$PSScriptRoot\comum.ps1"
Bloquear-SeModoJogo 'o teste de ferramentas'

$Modelo = @($Modelo | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })   # -File passa "a,b" como um texto so
if (-not $Modelo) { $Modelo = @('principal', 'rapida', 'segunda-opiniao', 'studio-agente' | ForEach-Object { Modelo-DoPapel $_ } | Select-Object -Unique) }
$cat = Ler-Catalogo
$exe = Achar-Exe 'llama.cpp' 'llama-server.exe'
$arqCsv = Join-Path $PastaLogs 'teste-ferramentas.csv'
New-Item -ItemType Directory -Force -Path $PastaLogs | Out-Null
if (-not (Test-Path -LiteralPath $arqCsv)) { Add-Content -LiteralPath $arqCsv -Encoding UTF8 -Value 'data;modelo;resultado;chamadas;nomes;args_ok;segundos;detalhe' }

$ferramentas = @(
    @{ type = 'function'; function = @{ name = 'obter_clima'; description = 'Clima atual de uma cidade.'
        parameters = @{ type = 'object'; properties = @{ cidade = @{ type = 'string' } }; required = @('cidade') } } }
    @{ type = 'function'; function = @{ name = 'converter_moeda'; description = 'Converte um valor entre duas moedas.'
        parameters = @{ type = 'object'; properties = @{ valor = @{ type = 'number' }; de = @{ type = 'string'; description = 'codigo ISO, ex.: USD' }; para = @{ type = 'string' } }; required = @('valor', 'de', 'para') } } }
)
$pedido = @{
    messages = @(@{ role = 'user'; content = 'Use as ferramentas: qual o clima agora em Goiania e quanto sao 100 dolares em reais?' })
    tools = $ferramentas; tool_choice = 'auto'; temperature = 0; max_tokens = 400
} | ConvertTo-Json -Depth 12

$inicio = Get-Date
# O servidor de teste fica no ar enquanto o modelo responde. Com uma chave sorteada, nenhum outro programa nem site o usa.
$chaveTeste = Nova-Chave 'teste-'
$cabecalho = @{ Authorization = "Bearer $chaveTeste" }
foreach ($id in $Modelo) {
    $m = @($cat.modelos | Where-Object { $_.id -eq $id }) | Select-Object -First 1
    if (-not $m) { Aviso "$id nao esta no catalogo"; continue }
    $gguf = @($m.arquivos | ForEach-Object { Caminho-Destino $m $_ }) | Where-Object { (Split-Path $_ -Leaf) -notmatch '^(mmproj|mtp-)' -and $_ -match '\.gguf$' } | Select-Object -First 1
    Titulo "Ferramentas: $id"
    $log = Join-Path $PastaLogs 'teste-ferramentas-servidor.log'
    $proc = Start-Process -FilePath $exe -ArgumentList @('-m', "`"$gguf`"", '--host', '127.0.0.1', '--port', "$Porta", '-c', '8192', '--fit', 'on', '--jinja', '--api-key', $chaveTeste, '--cors-origins', 'localhost') -WindowStyle Hidden -PassThru -RedirectStandardError $log
    $relogio = [Diagnostics.Stopwatch]::StartNew()
    $res = 'falhou'; $n = 0; $nomes = ''; $argsOk = $false; $detalhe = ''
    try {
        $pronto = $false
        while ($relogio.Elapsed.TotalSeconds -lt 240 -and -not $proc.HasExited) {
            try { if ((Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$Porta/health" -TimeoutSec 3).StatusCode -eq 200) { $pronto = $true; break } } catch {}
            Start-Sleep -Milliseconds 800
        }
        if (-not $pronto) { throw 'o modelo nao carregou' }
        $t0 = [Diagnostics.Stopwatch]::StartNew()
        $r = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Porta/v1/chat/completions" -Headers $cabecalho -ContentType 'application/json; charset=utf-8' -TimeoutSec 240 -Body ([Text.Encoding]::UTF8.GetBytes($pedido))
        $segs = $t0.Elapsed.TotalSeconds
        $chamadas = @($r.choices[0].message.tool_calls)
        $n = $chamadas.Count
        $nomes = ($chamadas | ForEach-Object { $_.function.name }) -join '+'
        $argsOk = $true
        foreach ($c in $chamadas) {
            try { $a = $c.function.arguments | ConvertFrom-Json } catch { $argsOk = $false; continue }
            if ($c.function.name -eq 'obter_clima' -and -not $a.cidade) { $argsOk = $false }
            if ($c.function.name -eq 'converter_moeda' -and -not ($a.valor -and $a.de -and $a.para)) { $argsOk = $false }
        }
        $duas = ($nomes -match 'obter_clima') -and ($nomes -match 'converter_moeda')
        $res = if ($n -ge 2 -and $duas -and $argsOk) { 'ok' } elseif ($n -ge 1 -and $argsOk) { 'parcial' } else { 'falhou' }
        $detalhe = ($chamadas | ForEach-Object { "$($_.function.name)($($_.function.arguments))" }) -join ' '
        # Modelos que chamam uma ferramenta por vez: devolve o resultado e ve se a segunda vem na rodada seguinte.
        if ($res -eq 'parcial') {
            $msgs = [Collections.ArrayList]@(@{ role = 'user'; content = 'Use as ferramentas: qual o clima agora em Goiania e quanto sao 100 dolares em reais?' })
            [void]$msgs.Add(@{ role = 'assistant'; content = ''; tool_calls = @($chamadas | ForEach-Object { @{ id = $_.id; type = 'function'; function = @{ name = $_.function.name; arguments = $_.function.arguments } } }) })
            foreach ($c in $chamadas) {
                $saida = if ($c.function.name -eq 'obter_clima') { '{"temperatura_c": 31, "ceu": "ensolarado"}' } else { '{"resultado": 540.0, "moeda": "BRL"}' }
                [void]$msgs.Add(@{ role = 'tool'; tool_call_id = $c.id; content = $saida })
            }
            $pedido2 = @{ messages = $msgs; tools = $ferramentas; tool_choice = 'auto'; temperature = 0; max_tokens = 400 } | ConvertTo-Json -Depth 12
            $r2 = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Porta/v1/chat/completions" -Headers $cabecalho -ContentType 'application/json; charset=utf-8' -TimeoutSec 240 -Body ([Text.Encoding]::UTF8.GetBytes($pedido2))
            $segunda = @($r2.choices[0].message.tool_calls)
            $nomes2 = ($segunda | ForEach-Object { $_.function.name }) -join '+'
            if ((($nomes + '+' + $nomes2) -match 'obter_clima') -and (($nomes + '+' + $nomes2) -match 'converter_moeda')) {
                $res = 'ok em 2 rodadas'; $n += $segunda.Count; $nomes = "$nomes, depois $nomes2"
                $detalhe += ' | 2a rodada: ' + (($segunda | ForEach-Object { "$($_.function.name)($($_.function.arguments))" }) -join ' ')
            }
        }
        if (-not $n) { $detalhe = 'sem tool_calls; texto: ' + ([string]$r.choices[0].message.content).Substring(0, [math]::Min(120, ([string]$r.choices[0].message.content).Length)) }
        Info ("{0}: {1} chamada(s) [{2}], argumentos {3}, {4:N1} s" -f $res, $n, $nomes, $(if ($argsOk) { 'validos' } else { 'invalidos' }), $segs)
        Info $detalhe
    } catch {
        $detalhe = $_.Exception.Message; $segs = 0
        Aviso "erro: $detalhe"
    } finally {
        if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
        Registrar-Gasto 'testar-ferramentas' $relogio.Elapsed.TotalSeconds 170
    }
    $det = ($detalhe -replace '[;\r\n]', ' ')
    Add-Content -LiteralPath $arqCsv -Encoding UTF8 -Value ([string]::Format([Globalization.CultureInfo]::InvariantCulture, '{0:s};{1};{2};{3};{4};{5};{6:F1};{7}', (Get-Date), $id, $res, $n, $nomes, $argsOk, $segs, $det))
}
Mostrar-GastoFinal 'testar-ferramentas' $inicio
