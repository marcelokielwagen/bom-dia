# Cria (ou recria) a tarefa "BomDia Robo" no Agendador do Windows: a cada 10 minutos, sem janela, com o usuario logado.
# Para remover: Unregister-ScheduledTask -TaskName "BomDia Robo" -Confirm:$false
$raiz = Split-Path -Parent $PSScriptRoot
$python = "$env:LOCALAPPDATA\Python\pythoncore-3.14-64\pythonw.exe"
$acao = New-ScheduledTaskAction -Execute $python -Argument "-I `"$raiz\scripts\robo_pc.py`"" -WorkingDirectory $raiz
$gatilho = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10)
$opcoes = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 9)
Register-ScheduledTask -TaskName "BomDia Robo" -Action $acao -Trigger $gatilho -Settings $opcoes -Description "Atualiza chuva, rio e noticias da pagina Bom Dia" -Force | Out-Null
Get-ScheduledTask -TaskName "BomDia Robo" | Select-Object TaskName, State
