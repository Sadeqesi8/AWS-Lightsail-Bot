import base64
import os
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

import boto3
from botocore.stub import Stubber
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric import rsa

import bot
import core


class Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.env = patch.dict(os.environ, DB=folder.name + "/test.db")
        self.env.start()
        self.addCleanup(self.env.stop)
        bot.owner = 7
        bot.bot = MagicMock()
        self.aws = boto3.client(
            "lightsail",
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",
        )
        self.stub = Stubber(self.aws)
        self.stub.activate()
        self.addCleanup(self.stub.assert_no_pending_responses)

    def state(self, state, ip="", static=False, arn="abc"):
        data = dict(
            arn=arn, state={"name": state}, publicIpAddress=ip, isStaticIp=static
        )
        self.stub.add_response(
            "get_instance", {"instance": data}, {"instanceName": "demo"}
        )

    def run_op(self, op="Change IP"):
        return core.change(self.aws, "demo", "abc", op, lambda x: None)

    def cycle(self, new):
        self.state("running", "192.0.2.1")
        self.stub.add_response("stop_instance", {}, dict(instanceName="demo"))
        self.state("stopped")
        self.stub.add_response("start_instance", {}, dict(instanceName="demo"))
        self.state("running")
        self.state("running", new)
        with patch("core.time.sleep"):
            return self.run_op()

    def test_change(self):
        self.assertIn("192.0.2.2", self.cycle("192.0.2.2"))
        self.assertIn("192.0.2.1", core.history("abc"))

    def test_same(self):
        self.assertIn("تغییر نکرد", self.cycle("192.0.2.1"))

    def test_static(self):
        self.state("running", "192.0.2.1", True)
        with self.assertRaises(core.Notice):
            self.run_op()

    def test_replaced(self):
        self.state("running", "192.0.2.1", arn="new")
        with self.assertRaises(core.Notice):
            self.run_op()

    def test_lock(self):
        with core.exclusive("abc"), core.exclusive("def"):
            with self.assertRaises(core.Notice), core.exclusive("abc"):
                pass

    def test_pem(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        raw = key.private_bytes(
            ser.Encoding.PEM, ser.PrivateFormat.TraditionalOpenSSL, ser.NoEncryption()
        )
        pw = b"1234567890123456"
        for v in [raw, base64.b64encode(raw)]:
            data = core.pem(v.decode())
            self.assertIn(b"OPENSSH PRIVATE KEY", data)
            self.assertEqual(
                ser.load_ssh_private_key(data, None).private_numbers(),
                key.private_numbers(),
            )

    def test_ports(self):
        self.assertEqual(core.port("tcp 22 ::/0")["ipv6Cidrs"], ["::/0"])
        for v in ["udp 0 ::/0", "tcp 45-22 0.0.0.0/0", "bad"]:
            with self.assertRaises(core.Notice):
                core.port(v)

    def test_callback(self):
        f = MagicMock()
        bot.menu("test", [("a", f)])
        kb = bot.bot.send_message.call_args.kwargs["reply_markup"]
        msg = NS(
            chat=NS(id=7, type="private"),
            reply_markup=bot.t.InlineKeyboardMarkup.de_json(kb.to_json()),
        )
        q = NS(
            message=msg,
            from_user=NS(id=8),
            id="123",
            data=kb.keyboard[0][0].callback_data,
        )
        bot.callback(q)
        f.assert_not_called()
        q.from_user.id = 7
        bot.callback(q)
        bot.callback(q)
        f.assert_called_once()

    def test_wrong_account(self):
        with patch("bot.client") as c, patch.dict(bot.accounts, dev="111111111111"):
            c.return_value.get_caller_identity.return_value = {
                "Account": "222222222222"
            }
            with self.assertRaises(core.Notice):
                bot.account("dev")

    def test_pages(self):
        f = MagicMock(side_effect=[dict(x=[1], nextPageToken="next"), dict(x=[2])])
        self.assertEqual(list(core.pages(f, "x")), [1, 2])
        f.assert_called_with(pageToken="next")

    def test_timeout(self):
        with self.assertRaises(core.Notice):
            core.wait_for(lambda: None, "running", seconds=0)

    def test_creation(self):
        with (
            patch("bot.client", return_value=self.aws),
            patch.dict(bot.accounts,dev="123"),
            patch("bot.region_list", return_value=[{"name":"us-east-1"}]),
            patch("bot.limit", 10, create=True),
            patch.object(bot.Server, "show") as show,
        ):
            args = dict(
                instanceNames=["demo"],
                availabilityZone="us-east-1a",
                blueprintId="ubuntu_24_04",
                bundleId="micro_3_0",
                ipAddressType="dualstack",
            )
            self.stub.add_response("get_instances", {"instances":[]}, {})
            self.stub.add_response(
                "create_instances", {"operations": []}, dict(args, keyPairName="mykey")
            )
            self.state("running", "192.0.2.3")
            bot.Wizard("dev", "us-east-1").create(args, "mykey")
            show.assert_called_once()

    def test_dns_guard(self):
        import json

        with (
            patch("extras.Path.exists", return_value=True),
            patch(
                "extras.Path.read_text",
                side_effect=[
                    json.dumps(
                        {
                            "arn": {
                                "zone": "a" * 32,
                                "record": "b" * 32,
                                "name": "example.org",
                            }
                        }
                    ),
                    "test",
                ],
            ),
            patch("extras.requests.request") as request,
        ):
            request.return_value.json.return_value = {
                "result": {"type": "A", "name": "different.org"}
            }
            self.assertIn("⚠", bot.extras.dns("arn", "192.0.2.2"))
            request.assert_called_once()
