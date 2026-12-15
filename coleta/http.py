"""Acesso HTTP comum aos coletores.

- truststore: o Python passa a usar o repositório de certificados do sistema. O Windows confia
  na ICP-Brasil, usada por Bradesco, Caixa, PagBank, Sicoob, Inter e outros (ver README).
- User-Agent do projeto, timeout e até 3 tentativas em falha transitória (rede, 429, 5xx).
"""
import time

import truststore

truststore.inject_into_ssl()

import requests  # noqa: E402 - precisa vir depois do inject_into_ssl()

HEADERS = {"User-Agent": "Mozilla/5.0 (letras-miudas-br; coleta de dados abertos)"}
TIMEOUT = 60
TENTATIVAS = 3
TRANSITORIOS = {429, 500, 502, 503, 504}

_sessao = requests.Session()
_sessao.headers.update(HEADERS)


def get_json(url, params=None):
    """GET que devolve o JSON. Repete em falha transitória; erro definitivo levanta exceção."""
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            r = _sessao.get(url, params=params, timeout=TIMEOUT)
            if r.status_code in TRANSITORIOS and tentativa < TENTATIVAS:
                time.sleep(2 * tentativa)
                continue
            r.raise_for_status()
            return r.json()
        except requests.exceptions.SSLError:
            raise  # certificado inválido não melhora tentando de novo
        except (requests.ConnectionError, requests.Timeout):
            if tentativa == TENTATIVAS:
                raise
            time.sleep(2 * tentativa)
    raise RuntimeError("inalcançável")
