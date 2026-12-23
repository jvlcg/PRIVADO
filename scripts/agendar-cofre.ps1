<#
.SYNOPSIS
  Cria (ou atualiza) a tarefa do Windows "Cofre", que abre a Central do Cofre sem janela e sem navegador.
  Serve para outro programa (o editor Estudio) ligar o Cofre pelo nome, sem ler este disco:
      schtasks /run /tn Cofre
  A tarefa nao tem horario: so roda quando alguem a inicia. E do seu usuario e nao precisa de administrador.
  Se a Central ja estiver aberta, a tarefa termina na hora sem fazer nada.
  Com a Central no ar, o resto e pelas rotas dela (http://127.0.0.1:8070): /api/ligar e /api/desligar.
.EXAMPLE
  .\agendar-cofre.ps1
  .\agendar-cofre.ps1 -Remover
#>
param([switch]$Remover)
. "$PSScriptRoot\comum.ps1"

$nome = 'Cofre'
if ($Remover) {
    Unregister-ScheduledTask -TaskName $nome -Confirm:$false -ErrorAction SilentlyContinue
    Ok "Tarefa '$nome' removida."
    return
}

$script = Join-Path $PSScriptRoot 'central.ps1'
$acao = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -SemNavegador"
# Sem limite de tempo (o padrao do Windows fecharia a Central depois de 3 dias) e nunca duas ao mesmo tempo.
$config = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $nome -Action $acao -Settings $config -Force `
    -Description 'Abre a Central do Cofre de IAs (http://127.0.0.1:8070) sem janela. Sem horario: roda quando um programa a inicia. Criada por scripts\agendar-cofre.ps1' | Out-Null

$t = Get-ScheduledTask -TaskName $nome
Ok "Tarefa '$nome' criada ($($t.State))."
Info 'Para ligar o Cofre por ela:  schtasks /run /tn Cofre'
Info 'Ela so abre a Central. Modelos, biblioteca e ComfyUI continuam desligados ate alguem pedir.'
