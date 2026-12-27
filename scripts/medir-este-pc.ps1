<#
.SYNOPSIS
  Mede os modelos pequenos NESTE computador, sem instalar nada: serve para ligar o SSD num PC emprestado (fraco,
  de preferencia) e saber o que cabe e a que velocidade roda nele. Mede so no processador e, se houver placa de
  video que o Vulkan enxergue, tambem nela.

  O resultado fica no SSD, em catalogo\medidas-<apelido>.json, e entra sozinho na lista unica de modelos
  (GET /api/lista), com o nome desta maquina. Nada e gravado no computador emprestado.

  Cada modelo e medido duas vezes seguidas (a primeira pergunta e a segunda, com o motor aquecido) e, quando tem
  cabeca MTP baixada, tambem com ela. Leva de 10 a 40 minutos, conforme a maquina. Ctrl+C para no meio: o que ja
  foi medido fica guardado.
.EXAMPLE
  .\medir-este-pc.ps1 -Apelido notebook-i5-8gb
  .\medir-este-pc.ps1 -Apelido pc-antigo -SoProcessador
  .\medir-este-pc.ps1 -Apelido ensaio -Modelos gemma-4-e2b
.NOTES
  O apelido descreve a maquina (letras minusculas, numeros e hifen). Nao use nome de pessoa: o arquivo vai para o
  GitHub junto com o catalogo.
#>
param(
    [string]$Apelido = '',
    [switch]$SoProcessador,
    [string[]]$Modelos = @('gemma-4-e2b', 'gemma-4-e4b', 'embeddinggemma-2')
)
. "$PSScriptRoot\comum.ps1"
$ErrorActionPreference = 'Continue'
# Aceita os modelos separados por virgula num texto so (e assim que chegam quando o script e chamado com -File).
$Modelos = @($Modelos | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })

if (-not $Apelido) {
    Write-Host ''
    Write-Host 'Um apelido para esta maquina (exemplo: notebook-i5-8gb). So letras minusculas, numeros e hifen.'
    Write-Host 'Nao use nome de pessoa.'
    $Apelido = (Read-Host 'Apelido').Trim()
}
if ($Apelido -notmatch '^[a-z0-9][a-z0-9-]{1,29}$' -or $Apelido -eq 'laboratorio') {
    throw 'Apelido invalido: use de 2 a 30 letras minusculas, numeros ou hifen (e nao "laboratorio").'
}

# O Python portatil do SSD: nada e instalado nesta maquina.
$python = Get-ChildItem -LiteralPath (Join-Path $PastaMotores 'python') -Filter 'python.exe' -Recurse -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch '\\(Scripts|bin)\\' } | Sort-Object FullName | Select-Object -Last 1
if (-not $python) { throw 'Python portatil nao encontrado em motores\python.' }
$medir = Join-Path $Raiz 'dev\ferramentas\medir.py'

# Os motores que rodam em qualquer PC: so processador e Vulkan. Ficam guardados em zip; abre na primeira vez.
function Motor-DeTeste([string]$tipo) {
    $pasta = Get-ChildItem -LiteralPath (Join-Path $PastaCache 'motores-de-teste') -Directory -Filter "llama-b*-$tipo" -ErrorAction SilentlyContinue |
        Sort-Object Name | Select-Object -Last 1
    if (-not $pasta) {
        $zip = Get-ChildItem -LiteralPath (Join-Path $PastaMotores 'llama.cpp-outras-maquinas') -Filter "llama-b*-bin-win-$tipo-x64.zip" -Recurse -ErrorAction SilentlyContinue |
            Sort-Object Name | Select-Object -Last 1
        if (-not $zip) { return $null }
        $destino = Join-Path $PastaCache ('motores-de-teste\' + ($zip.BaseName -replace '-bin-win', '' -replace '-x64$', ''))
        Info "Abrindo o motor ($($zip.Name))"
        Expand-Archive -LiteralPath $zip.FullName -DestinationPath $destino -Force
        $pasta = Get-Item -LiteralPath $destino
    }
    $exe = Get-ChildItem -LiteralPath $pasta.FullName -Filter 'llama-server.exe' -Recurse | Select-Object -First 1
    if ($exe) { return $exe.FullName }
    return $null
}

# O modelo tem cabeca MTP baixada (em uso ou so para medir)? Ela adianta varias palavras de uma vez; no laboratorio,
# foi so no processador que ela mais ajudou.
function Tem-Cabeca($m) {
    foreach ($a in @($m.arquivos)) {
        $p = Caminho-Destino $m $a
        if ((Split-Path $p -Leaf) -match '^mtp-' -and (Test-Path -LiteralPath $p)) { return $true }
    }
    return $false
}

function Versao-DoMotor([string]$exe) {
    if ($exe -match 'llama-(b\d+)') { return $Matches[1] }
    return 'b0'
}

Titulo "Medindo este computador como '$Apelido'"
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$ramGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
$placas = @(Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name })
Info "Processador: $($cpu.Name.Trim()) ($($cpu.NumberOfCores) nucleos, $($cpu.NumberOfLogicalProcessors) fios)"
Info "Memoria: $ramGb GB"
Info "Video: $($placas -join '; ')"

# O motor pede as bibliotecas do Visual C++, que um Windows recem-instalado pode nao ter. Sem elas ele nem abre, e o erro
# do Windows nao diz por que. Nada e instalado aqui: quem usa este computador decide.
$faltam = @('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll') | Where-Object { -not (Test-Path -LiteralPath (Join-Path $env:SystemRoot "System32\$_")) }
if ($faltam) {
    throw ("Este Windows nao tem as bibliotecas do Visual C++ que o motor pede ($($faltam -join ', ')). " +
           'Elas vem no instalador oficial da Microsoft (Visual C++ Redistributable, x64): https://aka.ms/vs/17/release/vc_redist.x64.exe')
}

$motorCpu = Motor-DeTeste 'cpu'
if (-not $motorCpu) { throw 'Motor de so processador nao encontrado (motores\llama.cpp-outras-maquinas).' }
$rotuloCpu = "cpu-$(Versao-DoMotor $motorCpu)"
$env:PYTHONIOENCODING = 'utf-8'
# Neste computador as portas do cofre nao sao do cofre: a medida nao fala com a Central nem com o servidor de modelos,
# e nenhum endereco ou chave vindo do ambiente daqui e usado (o medir.py tambem recusa, com --maquina).
foreach ($v in 'SABIO_LLM', 'SABIO_CHAVE', 'SABIO_KIWIX', 'COFRE_CENTRAL') { Remove-Item -Path "Env:$v" -ErrorAction SilentlyContinue }

# Memoria minima para cada modelo rodar so no processador com folga (medido no laboratorio: pico de RAM do motor).
$minimoRam = @{ 'gemma-4-e2b' = 6; 'gemma-4-e4b' = 12; 'embeddinggemma-2' = 4 }
$cat = Ler-Catalogo
$estado = Ler-Estado
$feitos = 0

Titulo '1. So no processador'
foreach ($id in $Modelos) {
    $m = $cat.modelos | Where-Object { $_.id -eq $id } | Select-Object -First 1
    if (-not $m) { Aviso "$id nao esta no catalogo"; continue }
    if (-not $estado.modelos[$id] -or -not $estado.modelos[$id].completo) { Aviso "$id nao esta baixado no SSD"; continue }
    if ($minimoRam.ContainsKey($id) -and $ramGb -lt $minimoRam[$id]) {
        Aviso "$id pulado: pede $($minimoRam[$id]) GB de memoria e esta maquina tem $ramGb GB"
        continue
    }
    Info "$id (pode levar alguns minutos)"
    & $python.FullName -I $medir $id --processador --exe $motorCpu --rotulo $rotuloCpu --maquina $Apelido | Out-Null
    $codigo = $LASTEXITCODE
    if ($codigo -eq 0) { Ok "$id medido no processador"; $feitos++ } else { Aviso "$id nao foi medido (codigo $codigo)" }
    if ($codigo -eq 0 -and (Tem-Cabeca $m)) {
        & $python.FullName -I $medir $id --processador --exe $motorCpu --rotulo "$rotuloCpu-mtp" --mtp-de $id --maquina $Apelido | Out-Null
        if ($LASTEXITCODE -eq 0) { Ok "$id medido no processador com a cabeca MTP"; $feitos++ } else { Aviso "$id com a cabeca MTP nao foi medido (codigo $LASTEXITCODE)" }
    }
}

if (-not $SoProcessador) {
    Titulo '2. Na placa de video, pelo Vulkan'
    $motorVulkan = Motor-DeTeste 'vulkan'
    $dispositivos = @()
    if ($motorVulkan) {
        # Linhas como "  Vulkan0: NVIDIA GeForce RTX 4070 (12282 MiB, 11000 MiB free)"
        $saida = (& $motorVulkan --list-devices 2>&1 | Out-String)
        foreach ($m in [regex]::Matches($saida, '(?m)^\s*(Vulkan\d+):\s*(.+?)\s*\((\d+) MiB')) {
            $dispositivos += [pscustomobject]@{ id = $m.Groups[1].Value; nome = $m.Groups[2].Value; mb = [int]$m.Groups[3].Value }
        }
    }
    if (-not $dispositivos.Count) { Info 'Nenhuma placa que o Vulkan enxergue: fica so a medida do processador.' }
    $n = 0
    foreach ($d in $dispositivos) {
        $rotulo = "vulkan-$(Versao-DoMotor $motorVulkan)" + $(if ($n -gt 0) { "-placa$n" } else { '' })
        $n++
        Info "$($d.id): $($d.nome), $($d.mb) MB"
        foreach ($id in $Modelos) {
            if (-not $estado.modelos[$id] -or -not $estado.modelos[$id].completo) { continue }
            if ($minimoRam.ContainsKey($id) -and $ramGb -lt $minimoRam[$id]) { continue }
            Info "  $id"
            & $python.FullName -I $medir $id --proprio --exe $motorVulkan --dispositivo $d.id --rotulo $rotulo --maquina $Apelido | Out-Null
            $codigo = $LASTEXITCODE
            if ($codigo -eq 0) { Ok "  $id medido em $($d.id)"; $feitos++ } else { Aviso "  $id nao foi medido em $($d.id) (codigo $codigo)" }
            $m = $cat.modelos | Where-Object { $_.id -eq $id } | Select-Object -First 1
            if ($codigo -eq 0 -and $m -and (Tem-Cabeca $m)) {
                & $python.FullName -I $medir $id --proprio --exe $motorVulkan --dispositivo $d.id --rotulo "$rotulo-mtp" --mtp-de $id --maquina $Apelido | Out-Null
                if ($LASTEXITCODE -eq 0) { Ok "  $id medido em $($d.id) com a cabeca MTP"; $feitos++ } else { Aviso "  $id com a cabeca MTP nao foi medido em $($d.id) (codigo $LASTEXITCODE)" }
            }
        }
    }
}

Write-Host ''
$arquivo = Join-Path $PastaCatalogo "medidas-$Apelido.json"
if ($feitos -gt 0 -and (Test-Path -LiteralPath $arquivo)) {
    Ok "$feitos medida(s) guardada(s) em catalogo\medidas-$Apelido.json"
    Info 'Pode fechar esta janela e tirar o SSD com seguranca. De volta ao seu PC, a lista de modelos ja mostra esta maquina.'
} else {
    Aviso 'Nenhuma medida foi guardada.'
    exit 1
}
