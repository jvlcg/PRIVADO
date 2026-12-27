<#
.SYNOPSIS
  Abre o ComfyUI portatil (imagem, video, musica e 3D) a partir do SSD, em http://127.0.0.1:8188
  Os modelos vem de modelos\imagem (SSD) e modelos\comfyui (cofre), configurados por instalar-motores.ps1.
  Para comecar: menu "Workflow" > "Browse Templates" e escolha o modelo (ex.: Z-Image Turbo).
.EXAMPLE
  .\iniciar-comfyui.ps1
  .\iniciar-comfyui.ps1 -Rede            # libera para outros aparelhos da sua rede
#>
param([int]$Porta = 8188, [switch]$Rede, [switch]$SemNavegador, [switch]$AtencaoRapida)
. "$PSScriptRoot\comum.ps1"
Bloquear-SeModoJogo 'o ComfyUI'

$pasta = Pasta-Motor 'comfyui'
if (-not $pasta) { throw 'ComfyUI nao instalado. Rode: .\instalar-motores.ps1 -Motor comfyui' }
$main = Get-ChildItem -LiteralPath $pasta -Recurse -Depth 2 -Filter 'main.py' -File | Where-Object { $_.Directory.Name -eq 'ComfyUI' } | Select-Object -First 1
if (-not $main) { throw "Nao achei ComfyUI\main.py em $pasta" }
$raizPortatil = $main.Directory.Parent.FullName
$python = Join-Path $raizPortatil 'python_embeded\python.exe'

# Entrada, saida e configuracoes ficam fora da pasta da versao (dev\comfyui): atualizar ou limpar
# versoes antigas do ComfyUI nunca apaga o que voce criou.
$dados = Join-Path $Raiz 'dev\comfyui'
foreach ($s in 'input', 'output', 'user', 'temp') { New-Item -ItemType Directory -Force -Path (Join-Path $dados $s) | Out-Null }
$a = @('-s', $main.FullName, '--windows-standalone-build', '--port', "$Porta",
       '--input-directory', (Join-Path $dados 'input'), '--output-directory', (Join-Path $dados 'output'),
       '--user-directory', (Join-Path $dados 'user'), '--temp-directory', (Join-Path $dados 'temp'))
if ($Rede) { $a += @('--listen', '0.0.0.0') }
if ($SemNavegador) { $a += '--disable-auto-launch' }
# Cofre offline: sem tentar a internet e sem os nos de servicos pagos na nuvem. So entram se a versao
# instalada tiver a opcao (v0.44 ou mais nova), para a versao de reserva continuar abrindo.
$opcoes = Get-Content -LiteralPath (Join-Path $main.Directory.FullName 'comfy\cli_args.py') -Raw -ErrorAction SilentlyContinue
foreach ($o in '--offline', '--disable-partner-nodes') { if ($opcoes -and $opcoes.Contains("`"$o`"")) { $a += $o } }
if ($AtencaoRapida -and $opcoes -and $opcoes.Contains('"--use-ck-attention"')) { $a += '--use-ck-attention' }

Titulo 'ComfyUI'
Info "Endereco: http://127.0.0.1:$Porta"
if ($Rede) { Aviso 'Aberto para a rede: o ComfyUI nao tem chave nem senha. Qualquer aparelho da mesma rede pode usa-lo.' }
Info 'Para comecar: Workflow > Browse Templates. Para parar: Ctrl+C.'
Mostrar-Estimativa 'comfyui' "$(Texto-Custo 2.5) por imagem, $(Texto-Custo 13) por objeto 3D, $(Texto-Custo 50) por video de 2 s, $(Texto-Custo 155) por animacao"
Push-Location $raizPortatil
[Environment]::CurrentDirectory = $raizPortatil
try { Executar-Nativo $python $a } finally { Pop-Location }
