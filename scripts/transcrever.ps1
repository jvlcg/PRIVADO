<#
.SYNOPSIS
  Transcreve um arquivo de audio com o whisper.cpp e o modelo Whisper do acervo.
  Gera .txt e .srt (legenda) ao lado do audio.
.EXAMPLE
  .\transcrever.ps1 -Audio C:\Users\voce\Desktop\reuniao.wav
  .\transcrever.ps1 -Audio entrevista.wav -Idioma en
.NOTES
  O whisper.cpp le WAV 16 kHz com certeza. Para MP3/M4A, converta antes com o ffmpeg:
  ffmpeg -i entrada.mp3 -ar 16000 -ac 1 saida.wav
#>
param(
    [Parameter(Mandatory = $true)][string]$Audio,
    [string]$Idioma = 'pt',
    [string]$Modelo = ''   # vazio: o do papel "transcricao" (catalogo\papeis.json)
)
. "$PSScriptRoot\comum.ps1"
Bloquear-SeModoJogo 'a transcricao'
if (-not $Modelo) { $Modelo = Modelo-DoPapel 'transcricao' 'whisper-large-v3-turbo' }

$cat = Ler-Catalogo
$m = $cat.modelos | Where-Object { $_.id -eq $Modelo } | Select-Object -First 1
if (-not $m) { throw "Modelo '$Modelo' nao esta no catalogo." }
$bin = Caminho-Destino $m $m.arquivos[0]
if (-not (Test-Path -LiteralPath $bin)) { throw "Modelo nao baixado. Rode: .\baixar-modelo.ps1 -Id $Modelo" }
$exe = Achar-Exe 'whisper.cpp' 'whisper-cli.exe'
$arqAudio = (Resolve-Path -LiteralPath $Audio).Path
$saida = [IO.Path]::ChangeExtension($arqAudio, $null).TrimEnd('.')

Titulo "Transcrevendo $(Split-Path $arqAudio -Leaf)"
# WAV de 16 kHz mono (o formato indicado) tem 32 mil bytes por segundo; ~1 Wh a cada 10 min de audio.
$minutos = (Get-Item -LiteralPath $arqAudio).Length / 32000 / 60
Mostrar-Estimativa 'transcrever' ([string]::Format($CulturaBR, '{0} para ~{1:N0} min de audio', (Texto-Custo ([math]::Max(0.05, $minutos / 10))), [math]::Max(1, $minutos)))
$inicio = Get-Date
# O whisper.cpp fecha com erro quando o caminho do modelo tem acento (C:\Users\Jose com acento, por exemplo). Por isso ele
# roda na pasta do modelo e recebe so o nome do arquivo. O audio e a legenda podem ter acento.
Push-Location -LiteralPath (Split-Path $bin -Parent)
try { Executar-Nativo $exe @('-m', (Split-Path $bin -Leaf), '-l', $Idioma, '-f', $arqAudio, '-otxt', '-osrt', '-of', $saida) }
finally { Pop-Location }
if ($LASTEXITCODE -eq 0) { Ok "Pronto: $saida.txt e $saida.srt" }
Mostrar-GastoFinal 'transcrever' $inicio
