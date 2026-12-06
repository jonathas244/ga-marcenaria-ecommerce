"""Script avançado de importação do catálogo do WhatsApp Business para o SQLite ga.db com associação de imagens."""
import os
import shutil
import sqlite3
import secrets
from pathlib import Path
from bs4 import BeautifulSoup
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "backend" / "instance" / "ga.db"
BACKUP_PATH = ROOT / "backend" / "instance" / "ga_backup_adv.db"
HTML_PATH = ROOT / "catalogo.html"
MEDIA_DIR = ROOT / "backend" / "instance" / "midias"
WHATSAPP_FILES = ROOT / "(1) WhatsApp_files"

def agora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def centavos(valor_str):
    if not valor_str:
        return 0
    try:
        limpo = valor_str.replace("R$", "").replace("\xa0", "").replace(".", "").replace(",", ".").strip()
        val = float(limpo)
        return int(round(val * 100))
    except ValueError:
        return 0

def main():
    print("Iniciando importação avançada do catálogo WhatsApp Business...")
    if not DB_PATH.exists():
        print("Erro: Banco de dados ga.db não encontrado.")
        return
    if not HTML_PATH.exists():
        print("Erro: catalogo.html não encontrado na raiz.")
        return

    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DB_PATH, BACKUP_PATH)
    print(f"Backup de segurança criado em: {BACKUP_PATH}")

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row

    html_content = HTML_PATH.read_text(encoding="utf-8", errors="ignore")
    soup = BeautifulSoup(html_content, "html.parser")

    items = soup.find_all(attrs={"data-testid": lambda x: x and "list-item" in x})
    print(f"Encontrados {len(items)} produtos no catálogo.")

    categorias_padrao = ["Balcão", "Cozinha", "Quarto", "Sala", "Banheiro", "Escritório", "Outros"]
    for cat in categorias_padrao:
        con.execute("INSERT OR IGNORE INTO categorias (nome, descricao) VALUES (?, ?)", (cat, "Categoria importada"))

    # Coletar imagens disponíveis na pasta de arquivos do WhatsApp
    imagens_disponiveis = []
    if WHATSAPP_FILES.exists():
        imagens_disponiveis = [f for f in WHATSAPP_FILES.glob("*.*") if f.suffix.lower() in ('.webp', '.jpg', '.jpeg', '.png')]

    img_idx = 0
    importados = 0

    for item in items:
        try:
            textos = item.get_text(separator="|", strip=True).split("|")
            preco_str = next((t for t in textos if "R$" in t), "R$ 0,00")
            p_centavos = centavos(preco_str)

            textos_limpos = [t for t in textos if t and "R$" not in t and len(t) > 1]
            if not textos_limpos:
                continue
            nome = textos_limpos[0]
            descricao = " | ".join(textos_limpos[1:]) if len(textos_limpos) > 1 else "Móvel importado do WhatsApp Business."

            cat_nome = "Balcão"
            lower_nome = (nome + " " + descricao).lower()
            if "cozinha" in lower_nome: cat_nome = "Cozinha"
            elif "quarto" in lower_nome or "guarda" in lower_nome: cat_nome = "Quarto"
            elif "sala" in lower_nome or "painel" in lower_nome: cat_nome = "Sala"
            elif "escritório" in lower_nome or "mesa" in lower_nome: cat_nome = "Escritório"
            elif "balcão" in lower_nome or "bancada" in lower_nome: cat_nome = "Balcão"

            con.execute("INSERT OR IGNORE INTO categorias (nome, descricao) VALUES (?, ?)", (cat_nome, "Categoria automática"))

            # Associar imagem local se houver
            imagem_url = ""
            if img_idx < len(imagens_disponiveis):
                src_img = imagens_disponiveis[img_idx]
                ext = src_img.suffix.lstrip('.')
                if ext == 'webp': mime_ext = 'webp'
                else: mime_ext = 'webp' # convertidas para webp se possível ou mantidas
                
                novo_nome = secrets.token_hex(20) + ".webp"
                dest_path = MEDIA_DIR / novo_nome
                shutil.copy2(src_img, dest_path)
                imagem_url = "/media/" + novo_nome
                img_idx += 1

            existe = con.execute("SELECT id FROM produtos WHERE nome = ? AND categoria = ?", (nome, cat_nome)).fetchone()
            if not existe:
                cur = con.execute(
                    "INSERT INTO produtos (nome, categoria, preco_centavos, imagem, descricao, desmontavel, detalhe_desmontagem, ativo, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
                    (nome, cat_nome, p_centavos, imagem_url, descricao, 1 if "desmont" in lower_nome else 0, "Desmontável sob medida", agora())
                )
                pid = cur.lastrowid
                if imagem_url:
                    con.execute("INSERT INTO produto_midias (produto_id, arquivo, tipo) VALUES (?, ?, ?)", (pid, novo_nome, "imagem"))
                importados += 1
        except Exception as e:
            print(f"Erro ao importar item: {e}")

    con.commit()
    con.close()
    print(f"Importação do catálogo WhatsApp concluída! {importados} novos produtos com fotos e categorias adicionados.")

if __name__ == "__main__":
    main()
