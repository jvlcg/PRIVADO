<#
.SYNOPSIS
  Fecha tudo que o cofre abriu (servidor de modelos, biblioteca, ComfyUI, conselho, Ollama)
  e libera a placa de video e a memoria. Use quando terminar de usar as IAs, para economizar energia.
  So fecha programas que rodam de dentro das pastas do cofre (motores e cache); nada do Windows.
  Se uma sincronizacao estiver baixando algo, o download para e continua na proxima vez.
.EXAMPLE
  .\parar-tudo.ps1
  .\parar-tudo.ps1 -Manter 1234,5678   # deixa estes processos abertos (a Central do Cofre usa isso)
  .\parar-tudo.ps1 -Porta 8080         # fecha so o servico que escuta nesta porta (8080 = servidor de modelos)
#>
param([string]$Manter = '', [int]$Porta = 0)
. "$PSScriptRoot\comum.ps1"

$manterIds = @($Manter -split ',' | Where-Object { $_.Trim() -match '^\d+$' } | ForEach-Object { [int]$_.Trim() })
if ($manterIds.Count -gt 0) {
    # Poupa tambem quem abriu esses processos (uv e o lancador do Python), senao a janela deles fecharia.
    $pais = @{}
    Get-CimInstance Win32_Process | ForEach-Object { $pais[[int]$_.ProcessId] = [int]$_.ParentProcessId }
    foreach ($id in @($manterIds)) {
        $atual = $id
        for ($n = 0; $n -lt 6 -and $pais.ContainsKey($atual) -and $pais[$atual] -gt 4; $n++) {
            $atual = $pais[$atual]
            $manterIds += $atual
        }
    }
}
$alvos = @(Processos-Cofre | Where-Object { $manterIds -notcontains $_.Id })
if ($Porta -gt 0) {
    # So o servico desta porta e os processos que ele abriu, e so se forem do cofre (a lista acima).
    $familia = New-Object 'System.Collections.Generic.HashSet[int]'
    foreach ($d in @(Get-NetTCPConnection -LocalPort $Porta -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })) { [void]$familia.Add([int]$d) }
    $paiDe = @{}
    Get-CimInstance Win32_Process | ForEach-Object { $paiDe[[int]$_.ProcessId] = [int]$_.ParentProcessId }
    do {
        $antes = $familia.Count
        foreach ($k in @($paiDe.Keys)) { if ($familia.Contains($paiDe[$k])) { [void]$familia.Add($k) } }
    } while ($familia.Count -gt $antes)
    $alvos = @($alvos | Where-Object { $familia.Contains($_.Id) })
}

if ($Porta -gt 0) { Titulo "Fechando o servico da porta $Porta" } else { Titulo 'Fechando o que o cofre abriu' }
if ($alvos.Count -eq 0) { Ok 'Nada do cofre estava aberto.' }
foreach ($p in $alvos) {
    # Fechar o servidor principal ja fecha os filhos dele; esses aparecem como encerrados aqui.
    if ($p.HasExited) { continue }
    try { Stop-Process -Id $p.Id -Force -ErrorAction Stop; Ok "$($p.ProcessName) (PID $($p.Id))" }
    catch { if (-not $p.HasExited) { Aviso "Nao consegui fechar $($p.ProcessName) (PID $($p.Id)): $($_.Exception.Message)" } }
}

Start-Sleep -Seconds 2
try {
    $uso = (& nvidia-smi --query-gpu=memory.used,power.draw --format=csv,noheader) | Select-Object -First 1
    Info "Placa de video agora: $uso (memoria usada, consumo)"
} catch {}
Info 'Para gastar ainda menos: suspenda o PC quando sair (Iniciar > Energia > Suspender).'
