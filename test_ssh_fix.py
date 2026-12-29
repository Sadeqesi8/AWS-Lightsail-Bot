from unittest import TestCase
from unittest.mock import patch
from pathlib import Path
import subprocess,tempfile,base64,re
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric import rsa
import core,ssh_setup as ssh,bot

class Login(TestCase):
    def test_native(self):
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        unlock=b'test-passphrase-123'
        raw=key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.TraditionalOpenSSL,ser.NoEncryption())
        with tempfile.TemporaryDirectory() as t:
            f=Path(t)/'key.pem'
            f.write_bytes(core.pem(base64.b64encode(raw).decode()))
            f.chmod(0o600)
            pub=subprocess.check_output(['ssh-keygen','-y','-P','','-f',str(f)]).strip()
            self.assertEqual(pub,key.public_key().public_bytes(ser.Encoding.OpenSSH,ser.PublicFormat.OpenSSH))
            script=ssh.launch('random-test-value',pub.decode())
            subprocess.run(['bash','-n'],input=script,text=True,check=True)
            self.assertNotIn('random-test-value',script)
            import crypt
            value=base64.b64decode(re.search("printf '%s' '([^']+)'",script)[1]).decode().strip()
            user,hashed=value.split(':')
            self.assertEqual(user,'ubuntu')
            self.assertEqual(crypt.crypt('random-test-value',hashed),hashed)
    def test_all(self):
        for mode in ('ipv4','ipv6','dualstack'):
            for r in bot.initial_rules('all',mode):
                self.assertEqual((r['fromPort'],r['toPort']),(0,65535))
    def test_no_false_success(self):
        from unittest.mock import Mock
        c=Mock()
        c.get_instance_access_details.return_value={'accessDetails':{'hostKeys':[{'fingerprintSHA256':'test'}]}}
        with patch('ssh_setup.connect',side_effect=ssh.HostMismatch()):
            self.assertIn('⚠',ssh.verify_key(c,{'publicIpAddress':'192.0.2.1','username':'ubuntu','name':'test'},Mock()))
