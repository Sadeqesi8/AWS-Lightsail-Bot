import unittest
from unittest.mock import patch,Mock
import bot
import ssh_setup

class KeyOnly(unittest.TestCase):
    @patch("bot.require")
    @patch("bot.is_owner",return_value=True)
    @patch("bot.menu")
    @patch("bot.client")
    def test_no_password_menu(self,client,menu,*_):
        wizard=bot.Wizard("a","us-east-2")
        wizard.review(("us-east-2a","ubuntu_24_04",{"price":5,"bundleId":"b"},"dualstack"),None,None,"demo")
        text,rows=menu.call_args.args[:2]
        self.assertIn("کلید SSH",text)
        self.assertNotIn("پسورد",text)
        self.assertNotIn("userData",rows[0][1].args[0])

    @patch("ssh_setup.paramiko.SSHClient")
    def test_key_only(self,client):
        key=Mock()
        ssh_setup.connect("192.0.2.1",["test"],key)
        options=client.return_value.connect.call_args.kwargs
        self.assertNotIn("password",options)
        self.assertIs(options["pkey"],key)
