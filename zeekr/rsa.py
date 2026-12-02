# -*- coding: utf-8 -*-
"""极简 RSA-1024 公钥加密（PKCS#1 v1.5），纯标准库实现。

为什么要自己写：
  小程序通道把手机号做了 RSA 加密（128 字节密文），而公钥由
  `GET /zeekrlife-app-user/v1/user/pub/secretConfig` 以 DER(base64) 形式下发。
  这里只需要「公钥 + 加密」两件事，用 pow(m, e, n) 就够，
  不想为此引入 cryptography 这种带二进制扩展的依赖。

DER 结构（SubjectPublicKeyInfo）：
  SEQUENCE {
      SEQUENCE { OID rsaEncryption, NULL }
      BIT STRING { SEQUENCE { INTEGER n, INTEGER e } }
  }
"""

import base64
import secrets


def _tlv(data, i=0):
    """读一个 TLV，返回 (tag, value, next_index)。"""
    tag = data[i]
    i += 1
    length = data[i]
    i += 1
    if length & 0x80:
        n = length & 0x7F
        length = int.from_bytes(data[i:i + n], "big")
        i += n
    return tag, data[i:i + length], i + length


def parse_public_key(b64: str):
    """从 base64(DER) 解析出 (n, e)。"""
    der = base64.b64decode(b64 + "=" * (-len(b64) % 4))
    _, seq, _ = _tlv(der, 0)                 # 外层 SEQUENCE
    _, _alg, i = _tlv(seq, 0)                # AlgorithmIdentifier
    _, bits, _ = _tlv(seq, i)                # BIT STRING
    bits = bits[1:]                          # 去掉首字节 unused-bits 计数
    _, rsa_seq, _ = _tlv(bits, 0)            # RSAPublicKey SEQUENCE
    _, n_raw, j = _tlv(rsa_seq, 0)           # INTEGER n
    _, e_raw, _ = _tlv(rsa_seq, j)           # INTEGER e
    return int.from_bytes(n_raw, "big"), int.from_bytes(e_raw, "big")


def encrypt(plaintext: bytes, n: int, e: int) -> bytes:
    """RSA/ECB/PKCS1Padding 加密。"""
    k = (n.bit_length() + 7) // 8
    if len(plaintext) > k - 11:
        raise ValueError("明文过长")
    ps = bytes(secrets.randbelow(255) + 1 for _ in range(k - len(plaintext) - 3))
    block = b"\x00\x02" + ps + b"\x00" + plaintext
    return pow(int.from_bytes(block, "big"), e, n).to_bytes(k, "big")


def encrypt_b64(text: str, pub_b64: str) -> str:
    """加密后返回 base64 字符串（与小程序 body 里的 mobile 字段一致）。"""
    n, e = parse_public_key(pub_b64)
    return base64.b64encode(encrypt(text.encode("utf-8"), n, e)).decode()
