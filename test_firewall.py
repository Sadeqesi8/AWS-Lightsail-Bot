from unittest import TestCase
from unittest.mock import patch,MagicMock
import bot
from core import port,Notice

class FirewallTests(TestCase):
    def test_dual(self):
        self.assertEqual(port("all dual"),dict(protocol="all",fromPort=0,toPort=65535,cidrs=["0.0.0.0/0"],ipv6Cidrs=["::/0"]))
        self.assertEqual(port("all 1-65535 0.0.0.0/0"),dict(protocol="all",fromPort=0,toPort=65535,cidrs=["0.0.0.0/0"]))
    def test_ping(self):
        self.assertEqual(port("ping 0.0.0.0/0"),dict(protocol="icmp",fromPort=8,toPort=0,cidrs=["0.0.0.0/0"]))
        self.assertEqual(port("ping ::/0"),dict(protocol="icmpv6",fromPort=128,toPort=0,ipv6Cidrs=["::/0"]))
    def test_reject(self):
        for text in ("all 22 ::/0","icmp ping ::/0","ping 7 ::/0","icmpv6 256:0 ::/0"):
            with self.assertRaises(Notice):
                port(text)
    def test_card(self):
        x=dict(state=dict(name="running"),publicIpAddress="192.0.2.1",privateIpAddress="10.0.0.1",ipv6Addresses=["2001:db8::1","::1"])
        text=bot.formatted(bot.card("<node>",x))
        self.assertIn("Public IPv4: <code>192.0.2.1</code>\nPrivate IPv4: <code>10.0.0.1</code>\nIPv6: <code>2001:db8::1</code>\nIPv6: <code>::1</code>",text)
        self.assertIn("&lt;node&gt;",text)
    def test_creation(self):
        self.assertEqual(len(bot.initial_rules("ping","dualstack")),2)
        self.assertEqual(bot.initial_rules("all","ipv6"),[port("all ::/0")])
    def test_confirmation(self):
        with patch("bot.client"),patch("bot.confirm") as confirm:
            srv=bot.Server("test","r","demo","arn")
            srv.open_rule("all dual")
            confirm.assert_called_once()
            srv.c.open_instance_public_ports.assert_not_called()
