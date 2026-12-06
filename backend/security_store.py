"""Persistência de segurança. Não guarda tokens, senhas, IPs ou e-mails em claro."""
from contextlib import closing
import hashlib
import hmac
import secrets
import sqlite3
import time
from pathlib import Path

SCHEMA_SEGURANCA = """
CREATE TABLE IF NOT EXISTS sessoes (
    token_hash TEXT PRIMARY KEY,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    criado_em INTEGER NOT NULL,
    expira_em INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessoes_usuario ON sessoes(usuario_id);
CREATE INDEX IF NOT EXISTS idx_sessoes_expira ON sessoes(expira_em);
CREATE TABLE IF NOT EXISTS tentativas_seguranca (
    chave_hash TEXT NOT NULL,
    instante INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tentativas_chave ON tentativas_seguranca(chave_hash, instante);
CREATE INDEX IF NOT EXISTS idx_tentativas_instante ON tentativas_seguranca(instante);
CREATE TABLE IF NOT EXISTS auditoria (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER REFERENCES usuarios(id) ON DELETE SET NULL,
    acao TEXT NOT NULL,
    recurso TEXT NOT NULL,
    recurso_id TEXT NOT NULL DEFAULT '',
    criado_em INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auditoria_usuario ON auditoria(usuario_id, criado_em);
CREATE TABLE IF NOT EXISTS schema_migrations (
    versao INTEGER PRIMARY KEY,
    aplicado_em INTEGER NOT NULL
);
INSERT OR IGNORE INTO schema_migrations VALUES (1, CAST(strftime('%s','now') AS INTEGER));
"""

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def chave_privada(secret, valor):
    if isinstance(secret, str):
        secret = secret.encode()
    return hmac.new(secret, valor.encode(), hashlib.sha256).hexdigest()


def consumir_limite(con, chaves, agora=None):
    """Reserva uma tentativa de forma atômica, inclusive entre processos.

    chaves: lista de (hash, limite, janela em segundos). Janelas de até 1h.
    Usar antes de qualquer escrita da operação de negócio.
    """
    t = int(time.time() if agora is None else agora)
    with con:
        con.execute('BEGIN IMMEDIATE')
        con.execute('DELETE FROM tentativas_seguranca WHERE instante <= ?', (t - 3600,))
        for chave, limite, janela in chaves:
            if not 0 < janela <= 3600:
                raise ValueError('Janela inválida')
            if con.execute('SELECT COUNT(*) FROM tentativas_seguranca WHERE chave_hash=? AND instante>?', (chave, t-janela)).fetchone()[0] >= limite:
                return False
        con.executemany('INSERT INTO tentativas_seguranca VALUES (?,?)', [(chave,t) for chave,_,_ in chaves])
    return True


def criar_sessao(con, usuario_id, duracao, anterior=None, agora=None):
    t = int(time.time() if agora is None else agora)
    token = secrets.token_urlsafe(32)
    with con:
        con.execute('DELETE FROM sessoes WHERE expira_em <= ?', (t,))
        revogar_sessao(con, anterior)
        con.execute('INSERT INTO sessoes VALUES (?,?,?,?)', (digest(token), usuario_id,t,t+duracao))
    return token


def usuario_sessao(con, token, agora=None):
    if not isinstance(token,str) or not 20 <= len(token) <= 128:
        return None
    t = int(time.time() if agora is None else agora)
    return con.execute('SELECT u.* FROM sessoes s JOIN usuarios u ON u.id=s.usuario_id WHERE s.token_hash=? AND s.expira_em>?', (digest(token),t)).fetchone()


def revogar_sessao(con, token):
    if isinstance(token,str) and 20 <= len(token) <= 128:
        con.execute('DELETE FROM sessoes WHERE token_hash=?', (digest(token),))


def auditar(con, uid, acao, recurso, rid=''):
    con.execute('INSERT INTO auditoria(usuario_id,acao,recurso,recurso_id,criado_em) VALUES (?,?,?,?,?)', (uid,acao,recurso,str(rid),int(time.time())))


def backup_banco(origem, destino):
    """Snapshot consistente, inclusive com SQLite em WAL; nunca sobrescreve."""
    origem, destino = Path(origem).resolve(), Path(destino).resolve()
    if not origem.is_file():
        raise FileNotFoundError('Banco de origem não encontrado.')
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd = destino.open('xb')
    fd.close()
    try:
        destino.chmod(0o600)
        with closing(sqlite3.connect(origem)) as src, closing(sqlite3.connect(destino)) as dst, dst:
            src.backup(dst)
            if dst.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup inválido.')
            # O backup contém dados pessoais, mas não precisa preservar sessões utilizáveis.
            dst.execute('DELETE FROM sessoes')
    except Exception:
        destino.unlink(missing_ok=True)
        raise
    return destino
