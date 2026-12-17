# Registra a tarefa diária do letras-miudas-br: Open Finance (CDB) + CDI + painel.
#
# Roda só com o usuário logado (LogonType Interactive): o Windows não guarda senha e o registro
# não precisa de elevação nem mexe em direito da conta. O pythonw.exe do projeto evita janela.
# Se o computador estiver desligado ou sem ninguém logado às 8h, roda assim que der
# (StartWhenAvailable). O log fica em atualizacao.log.
#
# Para desfazer:  Unregister-ScheduledTask -TaskName "letras-miudas-atualizar" -Confirm:$false

$ErrorActionPreference = "Stop"
$usuario = "$env:USERDOMAIN\$env:USERNAME"
$raiz    = "C:\Users\joaoz\letras-miudas-br"

$acao = New-ScheduledTaskAction `
    -Execute "$raiz\.venv\Scripts\pythonw.exe" `
    -Argument "atualizar.py" `
    -WorkingDirectory $raiz

$gatilho = New-ScheduledTaskTrigger -Daily -At 08:00

$config = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1)

$principal = New-ScheduledTaskPrincipal -UserId $usuario -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName "letras-miudas-atualizar" `
    -Action $acao -Trigger $gatilho -Settings $config -Principal $principal `
    -Description "Atualiza o painel de CDBs do Open Finance (letras-miudas-br): coleta do dia, CDI e painel. Idempotente." `
    -Force | Out-Null

$t = Get-ScheduledTask -TaskName "letras-miudas-atualizar"
"OK  usuario=$($t.Principal.UserId)  logon=$($t.Principal.LogonType)  estado=$($t.State)"
