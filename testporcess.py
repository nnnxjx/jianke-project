
import subprocess
import locale
import sys
 #reload(sys)
 #sys.setdefaultencoding('utf-8')
print(locale.getdefaultlocale())
cmd="cmd.exe"
# cmd = cmd.encode(locale.getdefaultlocale()[1])
_process = subprocess.Popen(cmd, shell=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
            )
# _process.stdin.write(('echo "[RPA][1] - 白云山"\n').encode('utf-8'))
_process.stdin.write(('echo [RPA][1] - 白云山\n').encode('utf-8'))
_process.stdin.flush()
# _process.stdin.close()
p=_process.stdout.readline()
print(p)
print(p.decode('cp936'))
# print(p.decode('utf-8'))
p=_process.stdout.readline()
print(p)
print(p.decode('cp936'))
p=_process.stdout.readline()
print(p)
print(p.decode('cp936'))
p=_process.stdout.readline()
print(p)
print(p.decode('utf-8'))
