"""Use boto3 from the project's Docker image, even on a bare host."""
import json
import re
import subprocess

PROBE = """
import json,sys,boto3
from botocore.config import Config
from botocore.exceptions import ClientError
try:
    args=json.load(sys.stdin)
    sts=boto3.client('sts',region_name='us-east-1', endpoint_url='https://sts.us-east-1.amazonaws.com',
        config=Config(connect_timeout=6,read_timeout=10,retries={'total_max_attempts':2}),**args)
    print(sts.get_caller_identity()['Account'])
except ClientError as error:
    print(error.response['Error']['Code'])
    sys.exit(2)
except Exception as error:
    print(type(error).__name__)
    sys.exit(3)
"""

class IdentityError(Exception):
    pass

def resolve(access,secret,session=''):
    if not access or not secret or (access.startswith('ASIA') and not session):
        raise IdentityError('Missing credentials or session token.')
    credentials=dict(aws_access_key_id=access,aws_secret_access_key=secret)
    if session:
        credentials['aws_session_token']=session
    try:
        result=subprocess.run(
            ['docker','compose','run','--rm','--no-deps','-T','bot','python','-c',PROBE],
            input=json.dumps(credentials),text=True,stdout=subprocess.PIPE,timeout=60)
    except (OSError,subprocess.TimeoutExpired):
        raise IdentityError('Docker or AWS STS unavailable. Check network and retry.') from None
    account=result.stdout.strip()
    if result.returncode or not re.fullmatch('[0-9]{12}',account):
        if account not in ('InvalidClientTokenId','SignatureDoesNotMatch','ExpiredToken','RequestExpired','AccessDenied','EndpointConnectionError','SSLError','ConnectTimeoutError','ReadTimeoutError'):
            account='Docker or STS error'
        raise IdentityError('AWS verification failed: '+account+'. No credentials saved.')
    return account
