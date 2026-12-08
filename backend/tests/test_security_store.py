"""Testes independentes do Flask, executáveis apenas com Python."""
import sqlite3
import tempfile
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from security_store import (SCHEMA_SEGURANCA, criar_sessao, usuario_sessao, revogar_sessao,
                            consumir_limite, chave_privada, auditar, backup_banco, digest)

class SegurancaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'teste.db'
        self.con = sqlite3.connect(self.path)
        self.con.execute('PRAGMA foreign_keys=ON')
        self.con.execute('CREATE TABLE usuarios(id INTEGER PRIMARY KEY, nome TEXT, tipo TEXT)')
        self.con.execute("INSERT INTO usuarios VALUES(1,'Cliente','cliente')")
        self.con.executescript(SCHEMA_SEGURANCA)
    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()
    def test_migracao_preserva_dados_e_repeticao(self):
        self.con.executescript(SCHEMA_SEGURANCA)
        self.assertEqual(self.con.execute('SELECT nome FROM usuarios').fetchone()[0],'Cliente')
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM schema_migrations').fetchone()[0],1)
    def test_sessao_expira_e_token_nao_guardado(self):
        token = criar_sessao(self.con,1,60,agora=100)
        self.assertEqual(self.con.execute('SELECT token_hash FROM sessoes').fetchone()[0],digest(token))
        self.assertEqual(usuario_sessao(self.con,token,159)[0],1)
        self.assertIsNone(usuario_sessao(self.con,token,160))
    def test_revogacao_e_rotacao(self):
        t1 = criar_sessao(self.con,1,60,agora=100)
        t2 = criar_sessao(self.con,1,60,anterior=t1,agora=101)
        self.assertIsNone(usuario_sessao(self.con,t1,102))
        self.assertIsNotNone(usuario_sessao(self.con,t2,102))
        revogar_sessao(self.con,t2)
        self.con.commit()
        self.assertIsNone(usuario_sessao(self.con,t2,103))
    def test_limite_persiste_em_outra_conexao(self):
        k=chave_privada('chave','email:cliente@exemplo.com')
        regras=[(k,2,60)]
        self.assertTrue(consumir_limite(self.con,regras,100))
        self.assertTrue(consumir_limite(self.con,regras,101))
        outra = sqlite3.connect(self.path)
        try:
            self.assertFalse(consumir_limite(outra,regras,102))
            self.assertTrue(consumir_limite(outra,regras,161))
        finally:
            outra.close()
    def test_limite_composto_nao_reserva_parcialmente(self):
        self.assertTrue(consumir_limite(self.con,[('a',1,60)],100))
        self.assertFalse(consumir_limite(self.con,[('b',1,60),('a',1,60)],101))
        self.assertTrue(consumir_limite(self.con,[('b',1,60)],102))
    def test_auditoria_e_rollback(self):
        auditar(self.con,1,'editar','produto',5)
        self.con.rollback()
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM auditoria').fetchone()[0],0)
        auditar(self.con,1,'editar','produto',5)
        self.con.commit()
        self.assertEqual(self.con.execute('SELECT acao,recurso_id FROM auditoria').fetchone(),('editar','5'))
    def test_backup_sem_sessoes_e_sem_sobrescrever(self):
        criar_sessao(self.con,1,60,agora=100)
        p=Path(self.tmp.name)/'backup.db'
        backup_banco(self.path,p)
        con = sqlite3.connect(p)
        try:
            self.assertEqual(con.execute('SELECT COUNT(*) FROM sessoes').fetchone()[0],0)
            self.assertEqual(con.execute('SELECT nome FROM usuarios').fetchone()[0],'Cliente')
        finally:
            con.close()
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM sessoes').fetchone()[0],1)
        with self.assertRaises(FileExistsError): backup_banco(self.path,p)

if __name__=='__main__': unittest.main()
