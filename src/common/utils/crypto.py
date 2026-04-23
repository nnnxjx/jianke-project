from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import load_der_public_key
import base64
from urllib.parse import urlparse, parse_qs
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding
from common.service import service
   
def generateKeyPairs():
    private_key = ec.generate_private_key(ec.SECP256K1(), default_backend())
    public_key = private_key.public_key()

    base64_public_key = base64.b64encode(public_key.public_bytes(
      encoding=serialization.Encoding.X962,
      format=serialization.PublicFormat.UncompressedPoint,
    )).decode()
    return  private_key, base64_public_key

def derive( private_key: ec.EllipticCurvePrivateKey, public_key_str: str):
    # public_key_str = 'MFYwEAYHKoZIzj0CAQYFK4EEAAoDQgAEsY2K9udQiBzjXnqmj995NR42KIYMKooIMMZUEKsnCKpIdwzv2XCCuW4FuODE4sG0Oma7fh/f5GtTOx8EgkQZnQ=='
    public_key = load_der_public_key(base64.b64decode(public_key_str))
    
    return base64.b64encode(private_key.exchange(ec.ECDH(), public_key))
  

def decryptAES256(content: str, sharekey: str):
    textparams = content.split(':')
    iv = bytes.fromhex(textparams[0])
    encrypted_data = bytes.fromhex(textparams[1])
    key = sharekey[:32]
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv), backend=default_backend())
    decryptor = cipher.decryptor()
    padder = padding.PKCS7(algorithms.AES.block_size).unpadder()
    decrypted_padded_data = decryptor.update(encrypted_data) + decryptor.finalize()
    result = padder.update(decrypted_padded_data) + padder.finalize()
    return result.decode('utf-8')
  
def getLoginData(account_token):
    publickey, token = service.getShopPublicKey()
    privatekey, base64publickey = generateKeyPairs()
    headers = {
      'token': token,
      'publickey': base64publickey
    }
    sharetoken = derive(privatekey, publickey)
    loginData = service.getShopAccount(account_token, headers)
    while 'success' in loginData:
      getLoginData(account_token)
    username = loginData['loginname']
    password = decryptAES256(loginData['password'], sharetoken)
    return username, password
