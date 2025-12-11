import os
import tos
from io import StringIO
from dotenv import load_dotenv

load_dotenv()

class ByteplusTOS:
    def __init__(self, bucket_name, endpoint, region):
        self.ak = os.getenv('TOS_ACCESS_KEY')
        self.sk = os.getenv('TOS_SECRET_KEY')
        self.bucket_name = bucket_name
        self.endpoint = endpoint
        self.region = region
        self.client = tos.TosClientV2(self.ak, self.sk, self.endpoint, self.region)
    
    def upload_object(self, object_key, content):
        try:
            content_io = StringIO(content)
            result = self.client.put_object(self.bucket_name, object_key, content=content_io)
            print(f'Uploaded {object_key} - Status: {result.status_code}')
            return True
        except tos.exceptions.TosClientError as e:
            print(f'Client error uploading {object_key}: {e.message}')
            return False
        except tos.exceptions.TosServerError as e:
            print(f'Server error uploading {object_key}: {e.code}')
            return False
        except Exception as e:
            print(f'Unknown error uploading {object_key}: {e}')
            return False