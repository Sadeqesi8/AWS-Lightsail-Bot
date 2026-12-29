import unittest
from unittest.mock import patch
import boto3
from botocore.stub import Stubber
import bot

class Quotas(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('bot.only_owner'))
        self.menu=self.enterContext(patch('bot.menu'))
        self.c=boto3.client('service-quotas',region_name='us-east-1',aws_access_key_id='test',aws_secret_access_key='test')
        self.client=self.enterContext(patch('bot.client',return_value=bot.monitoring.Traced(self.c,'dev','us-east-1','service-quotas')))
        self.stub=self.enterContext(Stubber(self.c))
        self.args=dict(ServiceCode='ec2',QuotaCode='L-1216C47A')
    def show(self):
        bot.quota_show('dev','us-east-1')
        self.stub.assert_no_pending_responses()
        self.client.assert_called_once_with('dev','us-east-1',service='service-quotas')
        return self.menu.call_args.args[0]
    def test_values(self):
        self.stub.add_response('get_aws_default_service_quota',{'Quota':{'Value':5.0}},self.args)
        self.stub.add_response('get_service_quota',{'Quota':{'Value':0.0}},self.args)
        msg=self.show()
        self.assertIn('5 vCPU',msg)
        self.assertIn('0 vCPU',msg)
    def test_partial(self):
        self.stub.add_response('get_aws_default_service_quota',{'Quota':{'Value':5}},self.args)
        self.stub.add_client_error('get_service_quota','AccessDeniedException','explicit deny in a service control policy',expected_params=self.args)
        msg=self.show()
        self.assertIn('SCP',msg)
        self.assertEqual(msg.count('5 vCPU'),1)
        self.assertIn('نامشخص',msg)
    def test_region(self):
        bot.quota_regions('dev')
        self.assertIn('Virginia',self.menu.call_args.args[1][0][0])
    def test_no_default(self):
        self.stub.add_client_error('get_aws_default_service_quota','AccessDeniedException',expected_params=self.args)
        self.stub.add_response('get_service_quota',{'Quota':{'Value':16}},self.args)
        self.assertIn('16 vCPU',self.show())
