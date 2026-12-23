<#
.SYNOPSIS
  Cria ou troca a chave de acesso so do Estudio (o editor de video) para o servidor de modelos.
  E separada da chave principal (catalogo\chave-api.txt): trocar uma nao afeta a outra.
  A chave nunca aparece na tela. Com -Variavel, ela vai para a variavel de usuario do Windows
  ESTUDIO_COFRE_CHAVE, que e de onde o Estudio le.
  O servidor de modelos le as chaves quando liga: depois de criar ou trocar, feche e ligue o chat.
.EXAMPLE
  .\chave-estudio.ps1 -Variavel            # cria (se faltar) e grava na variavel do Windows
  .\chave-estudio.ps1 -Trocar -Variavel    # gera outra chave: a antiga para de valer quando o chat reiniciar
  .\chave-estudio.ps1 -Remover             # apaga a chave e a variavel: o Estudio fica sem acesso
  .\chave-estudio.ps1                      # so diz se a chave existe e se a variavel confere
#>
param([switch]$Variavel, [switch]$Trocar, [switch]$Remover)
. "$PSScriptRoot\comum.ps1"

$nomeVariavel = 'ESTUDIO_COFRE_CHAVE'
Titulo 'Chave do Estudio'

if ($Remover) {
    if (Test-Path -LiteralPath $ArquivoChaveEstudio) {
        $lixo = Join-Path $Raiz '_para-apagar'
        New-Item -ItemType Directory -Force -Path $lixo | Out-Null
        Move-Item -LiteralPath $ArquivoChaveEstudio -Destination (Join-Path $lixo ("chave-estudio-{0}.txt" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))) -Force
        Ok 'Chave do Estudio tirada (o arquivo foi para _para-apagar).'
    } else { Info 'Nao havia chave do Estudio.' }
    # O arquivo de chaves do servidor e refeito ja sem a do Estudio (o servidor aberto ainda a aceita ate reiniciar).
    try { [void](Chaves-Servidor) } catch { Aviso $_.Exception.Message }
    [Environment]::SetEnvironmentVariable($nomeVariavel, $null, 'User')
    Ok "Variavel $nomeVariavel apagada."
    Info 'Feche e ligue o chat (menu 11 e depois 2) para a chave antiga parar de valer.'
    return
}

$existia = Test-Path -LiteralPath $ArquivoChaveEstudio
if ($Trocar -or -not $existia) {
    if ($Variavel -or $Trocar) {
        [IO.File]::WriteAllText($ArquivoChaveEstudio, (Nova-Chave 'estudio-'), (New-Object Text.UTF8Encoding $false))
        # O arquivo de chaves do servidor acompanha: so as chaves que valem agora, uma por linha.
        try { [void](Chaves-Servidor) } catch { Aviso $_.Exception.Message }
        if ($existia) { Ok 'Chave nova criada. A antiga para de valer quando o chat reiniciar.' } else { Ok 'Chave criada.' }
    }
}

if (-not (Test-Path -LiteralPath $ArquivoChaveEstudio)) {
    Info 'Ainda nao ha chave do Estudio. Para criar: .\chave-estudio.ps1 -Variavel'
    return
}
$chave = ([string](Get-Content -LiteralPath $ArquivoChaveEstudio -TotalCount 1)).Trim()
if (-not $chave) {
    Aviso 'catalogo\chave-estudio.txt esta vazio. Para criar outra chave: .\chave-estudio.ps1 -Trocar -Variavel'
    return
}
if ($Variavel) {
    [Environment]::SetEnvironmentVariable($nomeVariavel, $chave, 'User')
    Ok "Variavel de usuario $nomeVariavel gravada."
    Info 'Programas ja abertos nao enxergam a variavel nova: feche e abra o Estudio.'
}
$naVariavel = [Environment]::GetEnvironmentVariable($nomeVariavel, 'User')
if ($naVariavel -eq $chave) { Ok "A variavel $nomeVariavel confere com a chave." }
elseif ($naVariavel) { Aviso "A variavel $nomeVariavel tem outra chave. Rode: .\chave-estudio.ps1 -Variavel" }
else { Info "A variavel $nomeVariavel nao esta definida. Rode: .\chave-estudio.ps1 -Variavel" }

# O servidor so conhece a chave se ligou depois de ela existir.
$valendo = $false
try {
    $r = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8080/v1/models' -Headers @{ Authorization = "Bearer $chave" } -TimeoutSec 5
    $valendo = ($r.StatusCode -eq 200)
    if ($valendo) { Ok 'O servidor de modelos ja aceita esta chave.' }
} catch {
    if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -eq 401) {
        Aviso 'O servidor de modelos esta ligado com as chaves antigas: feche e ligue o chat (menu 11 e depois 2).'
    } else { Info 'O servidor de modelos esta desligado: a chave vale na proxima vez que ele ligar.' }
}
