"""Launcher must reject a dead redirector even when its Python wrapper lives."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('powershell.exe'), 'Windows PowerShell is unavailable')
class RelayStartupHealthTests(unittest.TestCase):
    def run_check(self, stdout='', stderr='', processes=None, driver_exit=None):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);out=root/'out';err=root/'err'
            out.write_text(stdout);err.write_text(stderr)
            helper=Path(__file__).with_name('relay_startup_health.ps1')
            quote=lambda s:"'"+str(s).replace("'","''")+"'"
            rows=processes if processes is not None else [(10,1,'python.exe'),(11,10,'python.exe'),(12,11,'windows-redirector.exe')]
            objects=','.join("[pscustomobject]@{ProcessId=%s;ParentProcessId=%s;Name='%s'}"%r for r in rows)
            script=f"""
$ErrorActionPreference='Stop'
. {quote(helper)}
function Get-CimInstance {{
 param($ClassName,$Filter,$ErrorAction)
 if ($ClassName -eq 'Win32_SystemDriver') {{ return [pscustomobject]@{{ExitCode={driver_exit or 0}}} }}
 return @({objects})
}}
function Start-Sleep {{ param($Milliseconds) }}
try {{
 Assert-XmodzRelayStarted -RelayProcessId 10 -StandardOutput {quote(out)} -StandardError {quote(err)} -TimeoutSeconds 1
 Write-Output 'READY'
}} catch {{ Write-Output $_.Exception.Message; exit 2 }}
"""
            task_script=root/'check.ps1';task_script.write_text(script)
            return subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(task_script)],
                                  text=True,capture_output=True,timeout=15)

    def test_nested_live_redirector_is_required_for_ready(self):
        result=self.run_check(stdout='[READY] application settings loaded')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('READY',result.stdout)

    def test_ready_log_does_not_override_dead_redirector(self):
        result=self.run_check(stdout='[READY] application settings loaded',stderr='Task failed: redirect daemon exited prematurely.',driver_exit=226)
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertIn('Windows security blocked',result.stdout)
        self.assertNotIn('\nREADY',result.stdout)

    def test_unrelated_redirector_does_not_make_wrapper_ready(self):
        result=self.run_check(processes=[(10,1,'python.exe'),(90,80,'windows-redirector.exe')])
        self.assertEqual(result.returncode,2,result.stderr)
        self.assertIn('did not become ready',result.stdout)


if __name__=='__main__':unittest.main()
