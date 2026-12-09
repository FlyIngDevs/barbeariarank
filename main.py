import os
import sqlite3
import hashlib
import hmac
import secrets
import shutil
import time
from urllib.parse import quote
from datetime import date, timedelta
from pathlib import Path
from typing import Optional, Union
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse

app = FastAPI(title="Barbearia Gamificada API")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
ADMIN_SESSION_SECRET = os.getenv("ADMIN_SESSION_SECRET", "")
ADMIN_SESSION_COOKIE = "barbearia_admin"
BARBER_SESSION_COOKIE = "barbearia_barbeiro"
ADMIN_SESSION_DURATION = 8 * 60 * 60
BASE_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_PATH = Path(os.getenv("DATABASE_PATH") or BASE_DIR / "database" / "barbearia.db")
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR") or BASE_DIR / "uploads")
PUBLIC_UPLOAD_DIR = UPLOAD_DIR / "public"
PRIVATE_EVIDENCE_DIR = UPLOAD_DIR / "evidence"
S3_BUCKET = os.getenv("S3_BUCKET", "").strip()
S3_REGION = os.getenv("S3_REGION") or os.getenv("AWS_REGION", "us-east-1")
S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL") or None
S3_PUBLIC_BASE_URL = os.getenv("S3_PUBLIC_BASE_URL", "").rstrip("/")
FRONTEND_DIR = BASE_DIR / "frontend"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes")
if os.name != "nt" and os.getenv("TZ"):
    time.tzset()
AVATAR_MAX_BYTES = 5 * 1024 * 1024
AVATAR_SIGNATURES = {
    "image/jpeg": (".jpg", lambda data: data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")),
    "image/png": (
        ".png",
        lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")
        and data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82"),
    ),
}

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

DB_INTEGRITY_ERRORS = (sqlite3.IntegrityError,) + (
    (psycopg.IntegrityError,) if psycopg is not None else ()
)

PUBLIC_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
PRIVATE_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(PUBLIC_UPLOAD_DIR)), name="uploads")


class PostgresCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, query, parameters=()):
        self._cursor.execute(query.replace("?", "%s"), parameters)
        return self

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class PostgresConnection:
    def __init__(self, connection):
        self._connection = connection

    def cursor(self):
        return PostgresCursor(self._connection.cursor())

    def execute(self, query, parameters=()):
        return self.cursor().execute(query, parameters)

    def execute_script(self, script):
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def __getattr__(self, name):
        return getattr(self._connection, name)


def get_s3_client():
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("Instale boto3 para habilitar o armazenamento S3.") from exc
    return boto3.client(
        "s3",
        region_name=S3_REGION,
        endpoint_url=S3_ENDPOINT_URL,
    )


def salvar_imagem(nome_arquivo: str, conteudo: bytes, content_type: str, privada=False) -> str:
    if S3_BUCKET:
        pasta = "evidence" if privada else "public"
        chave = f"{pasta}/{nome_arquivo}"
        get_s3_client().put_object(
            Bucket=S3_BUCKET,
            Key=chave,
            Body=conteudo,
            ContentType=content_type,
        )
        if privada:
            return f"/evidencias/{nome_arquivo}"
        if S3_PUBLIC_BASE_URL:
            base_url = S3_PUBLIC_BASE_URL
        elif S3_ENDPOINT_URL:
            base_url = f"{S3_ENDPOINT_URL.rstrip('/')}/{S3_BUCKET}"
        else:
            base_url = f"https://{S3_BUCKET}.s3.{S3_REGION}.amazonaws.com"
        return f"{base_url}/{quote(chave, safe='/')}"

    pasta = PRIVATE_EVIDENCE_DIR if privada else PUBLIC_UPLOAD_DIR
    with open(pasta / nome_arquivo, "wb") as arquivo:
        arquivo.write(conteudo)
    return f"/evidencias/{nome_arquivo}" if privada else f"/uploads/{nome_arquivo}"

@app.get("/")
def home():
    return FileResponse(FRONTEND_DIR / "index.html")

def get_db_connection():
    if DATABASE_URL:
        if psycopg is None:
            raise RuntimeError("Instale psycopg[binary] para conectar ao PostgreSQL.")
        return PostgresConnection(psycopg.connect(DATABASE_URL, row_factory=dict_row))
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = FULL")
    return conn


def valor_data_banco(valor: date) -> Union[date, str]:
    return valor if DATABASE_URL else valor.isoformat()


# =====================================================================
# COLE AQUI AS CLASSES NovoBarbeiro E NovaMissao:
# =====================================================================
class NovoBarbeiro(BaseModel):
    nome: str
    email: str
    senha: str


class AtualizarBarbeiro(BaseModel):
    nome: str
    email: str
    senha: Optional[str] = None


class NovaMissao(BaseModel):
    titulo: str
    descricao: Optional[str] = None
    pontos: int
    categoria: str  # 'sem_cliente' ou 'com_cliente'
    limite_diario: int = 1
    exige_evidencia: int = 1


class LoginAdmin(BaseModel):
    senha: str


class LoginBarbeiro(BaseModel):
    email: str
    senha: str


class AlterarSenhaBarbeiro(BaseModel):
    senha_atual: str
    nova_senha: str


class RegistroDiario(BaseModel):
    data_referencia: date
    clientes_atendidos: int = Field(ge=0)
    produtos_vendidos: int = Field(ge=0)
    servicos_extras: int = Field(ge=0)


class RegistroDiarioAdmin(RegistroDiario):
    barbeiro_id: int = Field(gt=0)


class NovaCampanha(BaseModel):
    nome: str
    data_inicio: date
    data_fim: date


class RevisaoConclusao(BaseModel):
    status: str


def hash_senha_barbeiro(senha: str) -> str:
    if len(senha) < 8:
        raise HTTPException(status_code=400, detail="A senha deve ter pelo menos 8 caracteres.")
    salt = secrets.token_bytes(16)
    derivada = hashlib.pbkdf2_hmac("sha256", senha.encode("utf-8"), salt, 310_000)
    return f"pbkdf2_sha256$310000${salt.hex()}${derivada.hex()}"


def verificar_senha_barbeiro(senha: str, senha_hash: str) -> bool:
    try:
        algoritmo, iteracoes, salt_hex, hash_hex = senha_hash.split("$", 3)
        if algoritmo != "pbkdf2_sha256":
            return False
        derivada = hashlib.pbkdf2_hmac(
            "sha256",
            senha.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iteracoes),
        )
        return hmac.compare_digest(derivada.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


def validar_sessao_barbeiro(token: Optional[str]) -> Optional[int]:
    if not token or not ADMIN_SESSION_SECRET:
        return None

    try:
        barbeiro_id_texto, expiracao_texto, assinatura = token.split(".", 2)
        barbeiro_id = int(barbeiro_id_texto)
        expiracao = int(expiracao_texto)
    except (ValueError, TypeError):
        return None

    if expiracao <= int(time.time()):
        return None

    mensagem = f"{barbeiro_id_texto}.{expiracao_texto}".encode("ascii")
    assinatura_esperada = hmac.new(
        ADMIN_SESSION_SECRET.encode("utf-8"),
        mensagem,
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(assinatura, assinatura_esperada):
        return None
    return barbeiro_id


def exigir_barbeiro(request: Request) -> int:
    if not ADMIN_SESSION_SECRET:
        raise HTTPException(
            status_code=503,
            detail="Configure ADMIN_SESSION_SECRET no ambiente do servidor.",
        )
    barbeiro_id = validar_sessao_barbeiro(request.cookies.get(BARBER_SESSION_COOKIE))
    if barbeiro_id is None:
        raise HTTPException(status_code=401, detail="Entre com seu usuário de barbeiro.")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM usuarios WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1",
        (barbeiro_id,),
    )
    barbeiro = cursor.fetchone()
    conn.close()
    if not barbeiro:
        raise HTTPException(status_code=401, detail="Conta de barbeiro inativa ou inexistente.")
    return barbeiro_id


def validar_sessao_admin(token: Optional[str]) -> bool:
    if not token or not ADMIN_SESSION_SECRET:
        return False

    try:
        expiracao_texto, assinatura = token.rsplit(".", 1)
        expiracao = int(expiracao_texto)
    except (ValueError, TypeError):
        return False

    if expiracao <= int(time.time()):
        return False

    assinatura_esperada = hmac.new(
        ADMIN_SESSION_SECRET.encode("utf-8"),
        expiracao_texto.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(assinatura, assinatura_esperada)


def exigir_admin(request: Request):
    if not ADMIN_PASSWORD or not ADMIN_SESSION_SECRET:
        raise HTTPException(
            status_code=503,
            detail="Configure ADMIN_PASSWORD e ADMIN_SESSION_SECRET no ambiente do servidor.",
        )
    if not validar_sessao_admin(request.cookies.get(ADMIN_SESSION_COOKIE)):
        raise HTTPException(status_code=401, detail="Acesso restrito ao gestor.")


@app.post("/admin/login")
def login_admin(dados: LoginAdmin, request: Request, response: Response):
    if not ADMIN_PASSWORD or not ADMIN_SESSION_SECRET:
        raise HTTPException(
            status_code=503,
            detail="Configure ADMIN_PASSWORD e ADMIN_SESSION_SECRET no ambiente do servidor.",
        )
    if not hmac.compare_digest(
        dados.senha.encode("utf-8"),
        ADMIN_PASSWORD.encode("utf-8"),
    ):
        raise HTTPException(status_code=401, detail="Senha do gestor incorreta.")

    expiracao = int(time.time()) + ADMIN_SESSION_DURATION
    expiracao_texto = str(expiracao)
    assinatura = hmac.new(
        ADMIN_SESSION_SECRET.encode("utf-8"),
        expiracao_texto.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    response.set_cookie(
        key=ADMIN_SESSION_COOKIE,
        value=f"{expiracao_texto}.{assinatura}",
        max_age=ADMIN_SESSION_DURATION,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
        path="/",
    )
    return {"mensagem": "Acesso autorizado."}


@app.get("/admin/session")
def estado_sessao_admin(request: Request):
    if not ADMIN_PASSWORD or not ADMIN_SESSION_SECRET:
        raise HTTPException(
            status_code=503,
            detail="Configure ADMIN_PASSWORD e ADMIN_SESSION_SECRET no ambiente do servidor.",
        )
    return {"autenticado": validar_sessao_admin(request.cookies.get(ADMIN_SESSION_COOKIE))}


@app.post("/admin/logout")
def logout_admin(request: Request, response: Response):
    response.delete_cookie(
        key=ADMIN_SESSION_COOKIE,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
        path="/",
    )
    return {"mensagem": "Sessão encerrada."}


@app.post("/barbeiro/login")
def login_barbeiro(dados: LoginBarbeiro, request: Request, response: Response):
    if not ADMIN_SESSION_SECRET:
        raise HTTPException(
            status_code=503,
            detail="Configure ADMIN_SESSION_SECRET no ambiente do servidor.",
        )

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, senha_hash
        FROM usuarios
        WHERE email = ? AND funcao = 'barbeiro' AND ativo = 1
        """,
        (dados.email.strip().lower(),),
    )
    barbeiro = cursor.fetchone()
    conn.close()
    if not barbeiro or not verificar_senha_barbeiro(dados.senha, barbeiro["senha_hash"]):
        raise HTTPException(status_code=401, detail="E-mail ou senha incorretos.")

    barbeiro_id = barbeiro["id"]
    expiracao_texto = str(int(time.time()) + ADMIN_SESSION_DURATION)
    barbeiro_id_texto = str(barbeiro_id)
    mensagem = f"{barbeiro_id_texto}.{expiracao_texto}".encode("ascii")
    assinatura = hmac.new(
        ADMIN_SESSION_SECRET.encode("utf-8"),
        mensagem,
        hashlib.sha256,
    ).hexdigest()
    response.set_cookie(
        key=BARBER_SESSION_COOKIE,
        value=f"{barbeiro_id_texto}.{expiracao_texto}.{assinatura}",
        max_age=ADMIN_SESSION_DURATION,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
        path="/",
    )
    return {"mensagem": "Acesso autorizado."}


@app.get("/barbeiro/session")
def estado_sessao_barbeiro(request: Request):
    if not ADMIN_SESSION_SECRET:
        raise HTTPException(
            status_code=503,
            detail="Configure ADMIN_SESSION_SECRET no ambiente do servidor.",
        )
    barbeiro_id = validar_sessao_barbeiro(request.cookies.get(BARBER_SESSION_COOKIE))
    if barbeiro_id is None:
        return {"autenticado": False}

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT nome FROM usuarios WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1",
        (barbeiro_id,),
    )
    barbeiro = cursor.fetchone()
    conn.close()
    if not barbeiro:
        return {"autenticado": False}
    return {"autenticado": True, "nome": barbeiro["nome"]}


@app.post("/barbeiro/logout")
def logout_barbeiro(request: Request, response: Response):
    response.delete_cookie(
        key=BARBER_SESSION_COOKIE,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="strict",
        path="/",
    )
    return {"mensagem": "Sessão encerrada."}


@app.get("/barbeiro")
def pagina_barbeiro():
    return FileResponse(FRONTEND_DIR / "dashboard.html")


def inicializar_banco_se_necessario():
    schema_file = BASE_DIR / "database" / (
        "schema_postgres.sql" if DATABASE_URL else "schema.sql"
    )
    seed_file = BASE_DIR / "database" / "seed.sql"
    if DATABASE_URL:
        conn = get_db_connection()
        banco_novo = conn.execute(
            "SELECT to_regclass('public.usuarios') AS tabela"
        ).fetchone()["tabela"] is None
        with open(schema_file, "r", encoding="utf-8") as f:
            conn.execute_script(f.read())
        if banco_novo and seed_file.exists():
            with open(seed_file, "r", encoding="utf-8") as f:
                conn.execute_script(f.read())
        conn.commit()
        conn.close()
        return

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    banco_novo = not os.path.exists(DB_PATH)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    with open(schema_file, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    if banco_novo:
        if os.path.exists(seed_file):
            with open(seed_file, "r", encoding="utf-8") as f:
                conn.executescript(f.read())
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = FULL")
    conn.commit()
    conn.close()


def migrar_uploads_existentes():
    if S3_BUCKET:
        return
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute(
        "SELECT id, avatar_url FROM usuarios WHERE avatar_url LIKE ?",
        ("/uploads/%",),
    )
    for row in cursor.fetchall():
        nome_arquivo = row["avatar_url"].rsplit("/", 1)[-1]
        origem = UPLOAD_DIR / nome_arquivo
        destino = PUBLIC_UPLOAD_DIR / nome_arquivo
        if origem.is_file() and not destino.exists():
            shutil.move(str(origem), str(destino))

    cursor.execute("SELECT valor FROM configuracoes WHERE chave = 'logo_url'")
    logo = cursor.fetchone()
    if logo and logo["valor"].startswith("/uploads/"):
        nome_arquivo = logo["valor"].rsplit("/", 1)[-1]
        origem = UPLOAD_DIR / nome_arquivo
        destino = PUBLIC_UPLOAD_DIR / nome_arquivo
        if origem.is_file() and not destino.exists():
            shutil.move(str(origem), str(destino))

    cursor.execute(
        "SELECT id, foto_evidencia_url FROM concluidos WHERE foto_evidencia_url LIKE ?",
        ("/uploads/%",),
    )
    for row in cursor.fetchall():
        nome_arquivo = row["foto_evidencia_url"].rsplit("/", 1)[-1]
        origem = UPLOAD_DIR / nome_arquivo
        destino = PRIVATE_EVIDENCE_DIR / nome_arquivo
        if origem.is_file() and not destino.exists():
            shutil.move(str(origem), str(destino))
        cursor.execute(
            "UPDATE concluidos SET foto_evidencia_url = ? WHERE id = ?",
            (f"/evidencias/{nome_arquivo}", row["id"]),
        )

    conn.commit()
    conn.close()


inicializar_banco_se_necessario()
migrar_uploads_existentes()


@app.get("/health")
def health_check():
    conn = get_db_connection()
    try:
        conn.execute("SELECT 1").fetchone()
    finally:
        conn.close()
    return {"status": "ok"}


def faixas_do_periodo():
    hoje = date.today()
    inicio_semana = hoje - timedelta(days=hoje.weekday())
    inicio_mes = hoje.replace(day=1)
    return {
        "semana": (inicio_semana, hoje),
        "mes": (inicio_mes, hoje),
    }


def obter_metricas_diarias(cursor, barbeiro_id: int, inicio: date, fim: date):
    cursor.execute(
        """
        SELECT
            COALESCE(SUM(clientes_atendidos), 0) AS clientes_atendidos,
            COALESCE(SUM(produtos_vendidos), 0) AS produtos_vendidos,
            COALESCE(SUM(servicos_extras), 0) AS servicos_extras
        FROM registros_diarios
        WHERE barbeiro_id = ? AND data_referencia BETWEEN ? AND ?
        """,
        (barbeiro_id, valor_data_banco(inicio), valor_data_banco(fim)),
    )
    return dict(cursor.fetchone())


def salvar_metricas_diarias(cursor, barbeiro_id: int, dados: RegistroDiario):
    if dados.data_referencia > date.today():
        raise HTTPException(status_code=400, detail="A data não pode estar no futuro.")
    cursor.execute(
        """
        INSERT INTO registros_diarios (
            barbeiro_id, data_referencia, clientes_atendidos, produtos_vendidos, servicos_extras
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (barbeiro_id, data_referencia) DO UPDATE SET
            clientes_atendidos = excluded.clientes_atendidos,
            produtos_vendidos = excluded.produtos_vendidos,
            servicos_extras = excluded.servicos_extras,
            atualizado_em = CURRENT_TIMESTAMP
        """,
        (
            barbeiro_id,
            valor_data_banco(dados.data_referencia),
            dados.clientes_atendidos,
            dados.produtos_vendidos,
            dados.servicos_extras,
        ),
    )


def obter_registro_diario(cursor, barbeiro_id: int, data_referencia: date):
    cursor.execute(
        """
        SELECT data_referencia, clientes_atendidos, produtos_vendidos, servicos_extras
        FROM registros_diarios
        WHERE barbeiro_id = ? AND data_referencia = ?
        """,
        (barbeiro_id, valor_data_banco(data_referencia)),
    )
    registro = cursor.fetchone()
    if registro:
        return dict(registro)
    return {
        "data_referencia": data_referencia.isoformat(),
        "clientes_atendidos": 0,
        "produtos_vendidos": 0,
        "servicos_extras": 0,
    }


@app.get("/barbeiro/dashboard")
def dashboard_barbeiro(barbeiro_id: int = Depends(exigir_barbeiro)):
    periodos = faixas_do_periodo()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, nome, avatar_url FROM usuarios WHERE id = ?",
        (barbeiro_id,),
    )
    barbeiro = dict(cursor.fetchone())
    metricas = {
        nome: obter_metricas_diarias(cursor, barbeiro_id, inicio, fim)
        for nome, (inicio, fim) in periodos.items()
    }
    cursor.execute(
        """
        SELECT data_referencia, clientes_atendidos, produtos_vendidos, servicos_extras
        FROM registros_diarios
        WHERE barbeiro_id = ? AND data_referencia = ?
        """,
        (barbeiro_id, valor_data_banco(date.today())),
    )
    registro_hoje = cursor.fetchone()
    conn.close()
    return {
        "barbeiro": barbeiro,
        "periodos": {
            nome: {"inicio": inicio.isoformat(), "fim": fim.isoformat()}
            for nome, (inicio, fim) in periodos.items()
        },
        "metricas": metricas,
        "registro_hoje": dict(registro_hoje) if registro_hoje else None,
    }


@app.get("/barbeiro/registros")
def obter_registro_barbeiro(
    data_referencia: date,
    barbeiro_id: int = Depends(exigir_barbeiro),
):
    conn = get_db_connection()
    cursor = conn.cursor()
    registro = obter_registro_diario(cursor, barbeiro_id, data_referencia)
    conn.close()
    return registro


@app.post("/barbeiro/registros")
def registrar_metricas_barbeiro(
    dados: RegistroDiario,
    barbeiro_id: int = Depends(exigir_barbeiro),
):
    if dados.data_referencia > date.today():
        raise HTTPException(status_code=400, detail="A data não pode estar no futuro.")
    conn = get_db_connection()
    cursor = conn.cursor()
    salvar_metricas_diarias(cursor, barbeiro_id, dados)
    conn.commit()
    conn.close()
    return {"mensagem": "Totais do dia salvos com sucesso."}


@app.post("/barbeiro/alterar-senha")
def alterar_senha_barbeiro(
    dados: AlterarSenhaBarbeiro,
    barbeiro_id: int = Depends(exigir_barbeiro),
):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT senha_hash FROM usuarios WHERE id = ?", (barbeiro_id,))
    barbeiro = cursor.fetchone()
    if not barbeiro or not verificar_senha_barbeiro(dados.senha_atual, barbeiro["senha_hash"]):
        conn.close()
        raise HTTPException(status_code=400, detail="A senha atual está incorreta.")

    nova_senha_hash = hash_senha_barbeiro(dados.nova_senha)
    cursor.execute(
        "UPDATE usuarios SET senha_hash = ? WHERE id = ?",
        (nova_senha_hash, barbeiro_id),
    )
    conn.commit()
    conn.close()
    return {"mensagem": "Senha alterada com sucesso."}


@app.get("/admin/dashboard")
def dashboard_gestor(_: None = Depends(exigir_admin)):
    periodos = faixas_do_periodo()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, nome, avatar_url
        FROM usuarios
        WHERE funcao = 'barbeiro' AND ativo = 1
        ORDER BY nome
        """
    )
    barbeiros = []
    for row in cursor.fetchall():
        barbeiro = dict(row)
        barbeiro["metricas"] = {
            nome: obter_metricas_diarias(cursor, barbeiro["id"], inicio, fim)
            for nome, (inicio, fim) in periodos.items()
        }
        barbeiros.append(barbeiro)
    conn.close()
    return {
        "periodos": {
            nome: {"inicio": inicio.isoformat(), "fim": fim.isoformat()}
            for nome, (inicio, fim) in periodos.items()
        },
        "barbeiros": barbeiros,
    }


@app.post("/admin/registros")
def registrar_metricas_gestor(
    dados: RegistroDiarioAdmin,
    _: None = Depends(exigir_admin),
):
    if dados.data_referencia > date.today():
        raise HTTPException(status_code=400, detail="A data não pode estar no futuro.")
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM usuarios WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1",
        (dados.barbeiro_id,),
    )
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Barbeiro ativo não encontrado.")
    salvar_metricas_diarias(cursor, dados.barbeiro_id, dados)
    conn.commit()
    conn.close()
    return {"mensagem": "Totais diários atualizados pelo gestor."}


@app.get("/admin/registros")
def obter_registro_gestor(
    barbeiro_id: int,
    data_referencia: date,
    _: None = Depends(exigir_admin),
):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM usuarios WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1",
        (barbeiro_id,),
    )
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Barbeiro ativo não encontrado.")
    registro = obter_registro_diario(cursor, barbeiro_id, data_referencia)
    conn.close()
    return registro


# ----------------------------------------------------------------------
# 1. LISTAR MISSÕES POR CATEGORIA (com_cliente / sem_cliente)
# ----------------------------------------------------------------------
@app.get("/missoes")
def listar_missoes(
    categoria: Optional[str] = None,
    barbeiro_id: int = Depends(exigir_barbeiro),
):
    conn = get_db_connection()
    cursor = conn.cursor()
    hoje = valor_data_banco(date.today())

    query = "SELECT * FROM missoes WHERE ativo = 1"
    params = []

    if categoria:
        query += " AND categoria = ?"
        params.append(categoria)

    cursor.execute(query, params)
    missoes = [dict(row) for row in cursor.fetchall()]

    for missao in missoes:
        cursor.execute(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(CASE WHEN status = 'pendente' THEN 1 END) AS pendentes
            FROM concluidos
            WHERE barbeiro_id = ?
              AND missao_id = ?
              AND data_referencia = ?
              AND status != 'recusado'
            """,
            (barbeiro_id, missao["id"], hoje),
        )
        contagem = cursor.fetchone()
        missao["feitos_hoje"] = contagem["total"]
        missao["pendentes_hoje"] = contagem["pendentes"]

    conn.close()
    return missoes


# ----------------------------------------------------------------------
# 2. CONCLUIR MISSÃO (Com upload de foto e controle de limite diário)
# ----------------------------------------------------------------------
@app.post("/missoes/concluir")
async def concluir_missao(
    missao_id: int = Form(...),
    observacao: Optional[str] = Form(None),
    foto: Optional[UploadFile] = File(None),
    barbeiro_id: int = Depends(exigir_barbeiro),
):
    conn = get_db_connection()
    cursor = conn.cursor()

    # A. Verifica se a missão existe e pega o limite diário e pontos
    cursor.execute("SELECT * FROM missoes WHERE id = ? AND ativo = 1", (missao_id,))
    missao = cursor.fetchone()
    if not missao:
        conn.close()
        raise HTTPException(status_code=404, detail="Missão ativa não encontrada.")

    if missao["exige_evidencia"] and not foto:
        conn.close()
        raise HTTPException(status_code=400, detail="Esta missão exige uma foto de evidência.")

    conteudo_foto = None
    extensao_foto = None
    if foto:
        tipo_arquivo = AVATAR_SIGNATURES.get(foto.content_type)
        if not tipo_arquivo:
            conn.close()
            raise HTTPException(status_code=400, detail="Envie uma imagem JPEG ou PNG.")
        conteudo_foto = await foto.read(AVATAR_MAX_BYTES + 1)
        if len(conteudo_foto) > AVATAR_MAX_BYTES:
            conn.close()
            raise HTTPException(status_code=413, detail="A evidência deve ter no máximo 5 MB.")
        extensao_foto, validar_assinatura = tipo_arquivo
        if not validar_assinatura(conteudo_foto):
            conn.close()
            raise HTTPException(status_code=400, detail="O arquivo enviado não é uma imagem válida.")

    hoje = valor_data_banco(date.today())

    # B. Checa quantas vezes o barbeiro já fez essa missão hoje
    cursor.execute(
        """
        SELECT COUNT(*) as total FROM concluidos 
        WHERE barbeiro_id = ? AND missao_id = ? AND data_referencia = ? AND status != 'recusado'
        """,
        (barbeiro_id, missao_id, hoje),
    )
    concluidas_hoje = cursor.fetchone()["total"]

    if concluidas_hoje >= missao["limite_diario"]:
        conn.close()
        raise HTTPException(
            status_code=400,
            detail=f"Limite diário desta missão ({missao['limite_diario']}x por dia) já foi atingido!",
        )

    foto_url = None
    if conteudo_foto is not None and extensao_foto:
        nome_arquivo = f"b{barbeiro_id}_m{missao_id}_{os.urandom(8).hex()}{extensao_foto}"
        foto_url = salvar_imagem(
            nome_arquivo,
            conteudo_foto,
            foto.content_type or "application/octet-stream",
            privada=True,
        )

    status = "pendente" if missao["exige_evidencia"] else "aprovado"
    cursor.execute(
        """
        INSERT INTO concluidos (barbeiro_id, missao_id, pontos_ganhos, foto_evidencia_url, observacao, status, data_referencia)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            barbeiro_id,
            missao_id,
            missao["pontos"],
            foto_url,
            observacao,
            status,
            hoje,
        ),
    )

    conn.commit()
    conn.close()

    return {
        "mensagem": (
            "Evidência enviada para aprovação."
            if status == "pendente"
            else "Missão concluída com sucesso!"
        ),
        "pontos_ganhos": missao["pontos"] if status == "aprovado" else 0,
        "status": status,
    }


@app.get("/manifest.json")
def manifest():
    return FileResponse(
        FRONTEND_DIR / "manifest.json",
        media_type="application/manifest+json",
    )


@app.get("/evidencias/{nome_arquivo}")
def obter_evidencia(nome_arquivo: str, request: Request):
    if Path(nome_arquivo).name != nome_arquivo:
        raise HTTPException(status_code=404, detail="Evidência não encontrada.")

    admin_autenticado = validar_sessao_admin(request.cookies.get(ADMIN_SESSION_COOKIE))
    barbeiro_id = validar_sessao_barbeiro(request.cookies.get(BARBER_SESSION_COOKIE))
    if not admin_autenticado and barbeiro_id is None:
        raise HTTPException(status_code=401, detail="Entre para consultar esta evidência.")

    conn = get_db_connection()
    cursor = conn.cursor()
    if barbeiro_id is not None and not admin_autenticado:
        cursor.execute(
            "SELECT id FROM usuarios WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1",
            (barbeiro_id,),
        )
        if not cursor.fetchone():
            conn.close()
            raise HTTPException(status_code=401, detail="Conta de barbeiro inativa ou inexistente.")

    cursor.execute(
        """
        SELECT barbeiro_id
        FROM concluidos
        WHERE foto_evidencia_url = ?
        """,
        (f"/evidencias/{nome_arquivo}",),
    )
    registro = cursor.fetchone()
    conn.close()
    if not registro:
        raise HTTPException(status_code=404, detail="Evidência não encontrada.")
    if not admin_autenticado and registro["barbeiro_id"] != barbeiro_id:
        raise HTTPException(status_code=403, detail="Você não tem acesso a esta evidência.")

    if S3_BUCKET:
        caminho_local = PRIVATE_EVIDENCE_DIR / nome_arquivo
        if caminho_local.is_file():
            return FileResponse(caminho_local, headers={"Cache-Control": "private, no-store"})
        objeto = get_s3_client().get_object(Bucket=S3_BUCKET, Key=f"evidence/{nome_arquivo}")
        return Response(
            content=objeto["Body"].read(),
            media_type=objeto.get("ContentType", "application/octet-stream"),
            headers={"Cache-Control": "private, no-store"},
        )

    caminho = PRIVATE_EVIDENCE_DIR / nome_arquivo
    if not caminho.is_file():
        raise HTTPException(status_code=404, detail="Arquivo de evidência não encontrado.")
    return FileResponse(caminho, headers={"Cache-Control": "private, no-store"})


@app.get("/configuracao/logo")
def obter_logo_barbearia():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT valor FROM configuracoes WHERE chave = 'logo_url'")
    configuracao = cursor.fetchone()
    conn.close()
    return {"logo_url": configuracao["valor"] if configuracao else None}


@app.post("/admin/logo")
async def atualizar_logo_barbearia(
    logo: UploadFile = File(...),
    _: None = Depends(exigir_admin),
):
    tipo_arquivo = AVATAR_SIGNATURES.get(logo.content_type)
    if not tipo_arquivo:
        raise HTTPException(status_code=400, detail="Envie uma imagem JPEG ou PNG.")

    conteudo = await logo.read(AVATAR_MAX_BYTES + 1)
    if len(conteudo) > AVATAR_MAX_BYTES:
        raise HTTPException(status_code=413, detail="O logo deve ter no máximo 5 MB.")

    extensao, validar_assinatura = tipo_arquivo
    if not validar_assinatura(conteudo):
        raise HTTPException(status_code=400, detail="O arquivo enviado não é uma imagem válida.")

    nome_arquivo = f"logo_{os.urandom(8).hex()}{extensao}"
    logo_url = salvar_imagem(
        nome_arquivo,
        conteudo,
        logo.content_type or "application/octet-stream",
    )
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO configuracoes (chave, valor)
        VALUES ('logo_url', ?)
        ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor
        """,
        (logo_url,),
    )
    conn.commit()
    conn.close()
    return {"mensagem": "Logo da barbearia atualizado.", "logo_url": logo_url}


# ----------------------------------------------------------------------
# 3. RANKING DE BARBEIROS (Leaderboard em tempo real)
# ----------------------------------------------------------------------
@app.get("/ranking")
def obter_ranking():
    conn = get_db_connection()
    cursor = conn.cursor()

    query = """
    SELECT 
        u.id,
        u.nome,
        u.avatar_url,
        COALESCE(SUM(CASE WHEN c.status = 'aprovado' THEN c.pontos_ganhos ELSE 0 END), 0) AS pontos_totais,
        COUNT(CASE WHEN c.status = 'aprovado' THEN c.id END) AS missoes_concluidas
    FROM usuarios u
    LEFT JOIN concluidos c ON c.barbeiro_id = u.id
    WHERE u.funcao = 'barbeiro' AND u.ativo = 1
    GROUP BY u.id, u.nome, u.avatar_url
    ORDER BY pontos_totais DESC, missoes_concluidas DESC, u.nome ASC
    """

    cursor.execute(query)
    ranking = [dict(row) for row in cursor.fetchall()]
    conn.close()

    return ranking


@app.get("/campanhas")
def listar_campanhas():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, nome, data_inicio, data_fim FROM campanhas ORDER BY data_inicio DESC, id DESC"
    )
    campanhas = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return campanhas


@app.get("/campanhas/{campanha_id}/ranking")
def ranking_campanha(campanha_id: int):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, nome, data_inicio, data_fim FROM campanhas WHERE id = ?",
        (campanha_id,),
    )
    campanha = cursor.fetchone()
    if not campanha:
        conn.close()
        raise HTTPException(status_code=404, detail="Campanha não encontrada.")

    cursor.execute(
        """
        SELECT
            u.id,
            u.nome,
            u.avatar_url,
            COALESCE(SUM(c.pontos_ganhos), 0) AS pontos_totais,
            COUNT(c.id) AS missoes_concluidas
        FROM usuarios u
        LEFT JOIN concluidos c
            ON c.barbeiro_id = u.id
            AND c.status = 'aprovado'
            AND c.data_referencia BETWEEN ? AND ?
        WHERE u.funcao = 'barbeiro' AND u.ativo = 1
        GROUP BY u.id, u.nome, u.avatar_url
        ORDER BY pontos_totais DESC, missoes_concluidas DESC, u.nome ASC
        """,
        (campanha["data_inicio"], campanha["data_fim"]),
    )
    ranking = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return {"campanha": dict(campanha), "ranking": ranking}


@app.post("/admin/campanhas")
def criar_campanha(dados: NovaCampanha, _: None = Depends(exigir_admin)):
    nome = dados.nome.strip()
    if not nome:
        raise HTTPException(status_code=400, detail="O nome da campanha é obrigatório.")
    if dados.data_fim < dados.data_inicio:
        raise HTTPException(status_code=400, detail="A data final deve ser igual ou posterior à inicial.")

    conn = get_db_connection()
    cursor = conn.cursor()
    returning_id = " RETURNING id" if DATABASE_URL else ""
    cursor.execute(
        f"INSERT INTO campanhas (nome, data_inicio, data_fim) VALUES (?, ?, ?){returning_id}",
        (nome, valor_data_banco(dados.data_inicio), valor_data_banco(dados.data_fim)),
    )
    campanha_id = cursor.fetchone()["id"] if DATABASE_URL else cursor.lastrowid
    conn.commit()
    conn.close()
    return {"mensagem": "Campanha criada. O ranking inicia zerado nesse período.", "id": campanha_id}


@app.get("/admin")
def admin_page():
    return FileResponse(FRONTEND_DIR / "admin.html")


@app.get("/usuarios")
def listar_barbeiros(_: None = Depends(exigir_admin)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, nome, email, funcao, ativo
        FROM usuarios
        WHERE funcao = 'barbeiro' AND ativo = 1
        ORDER BY nome ASC
        """
    )
    barbeiros = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return barbeiros


@app.post("/usuarios/{barbeiro_id}/avatar")
async def atualizar_avatar(
    barbeiro_id: int,
    foto: UploadFile = File(...),
    _: None = Depends(exigir_admin),
):
    tipo_arquivo = AVATAR_SIGNATURES.get(foto.content_type)
    if not tipo_arquivo:
        raise HTTPException(status_code=400, detail="Envie uma imagem JPEG ou PNG.")

    conteudo = await foto.read(AVATAR_MAX_BYTES + 1)
    if len(conteudo) > AVATAR_MAX_BYTES:
        raise HTTPException(status_code=413, detail="A imagem deve ter no máximo 5 MB.")

    extensao, validar_assinatura = tipo_arquivo
    if not validar_assinatura(conteudo):
        raise HTTPException(status_code=400, detail="O arquivo enviado não é uma imagem válida.")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM usuarios WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1",
        (barbeiro_id,),
    )
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="Barbeiro não encontrado.")

    nome_arquivo = f"barbeiro_{barbeiro_id}_{os.urandom(8).hex()}{extensao}"
    avatar_url = salvar_imagem(
        nome_arquivo,
        conteudo,
        foto.content_type or "application/octet-stream",
    )
    cursor.execute(
        "UPDATE usuarios SET avatar_url = ? WHERE id = ?",
        (avatar_url, barbeiro_id),
    )
    conn.commit()
    conn.close()
    return {"mensagem": "Foto do barbeiro atualizada.", "avatar_url": avatar_url}


@app.post("/admin/barbeiros")
def cadastrar_barbeiro(dados: NovoBarbeiro, _: None = Depends(exigir_admin)):
    nome = dados.nome.strip()
    email = dados.email.strip().lower()
    if not nome or not email:
        raise HTTPException(status_code=400, detail="Nome e e-mail são obrigatórios.")
    senha_hash = hash_senha_barbeiro(dados.senha)

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        returning_id = " RETURNING id" if DATABASE_URL else ""
        cursor.execute(
            f"""
            INSERT INTO usuarios (nome, email, senha_hash, funcao, ativo)
            VALUES (?, ?, ?, 'barbeiro', 1)
            {returning_id}
            """,
            (nome, email, senha_hash),
        )
        novo_id = cursor.fetchone()["id"] if DATABASE_URL else cursor.lastrowid
        conn.commit()
    except DB_INTEGRITY_ERRORS:
        conn.close()
        raise HTTPException(status_code=400, detail="Já existe um usuário com este e-mail.")

    conn.close()
    return {"mensagem": "Barbeiro cadastrado com sucesso!", "id": novo_id}


@app.get("/admin/barbeiros")
def listar_barbeiros_admin(_: None = Depends(exigir_admin)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, nome, email
        FROM usuarios
        WHERE funcao = 'barbeiro' AND ativo = 1
        ORDER BY nome ASC
        """
    )
    barbeiros = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return barbeiros


@app.put("/admin/barbeiros/{barbeiro_id}")
def atualizar_barbeiro(
    barbeiro_id: int,
    dados: AtualizarBarbeiro,
    _: None = Depends(exigir_admin),
):
    nome = dados.nome.strip()
    email = dados.email.strip().lower()
    if not nome or not email:
        raise HTTPException(status_code=400, detail="Nome e e-mail são obrigatórios.")
    senha_hash = hash_senha_barbeiro(dados.senha) if dados.senha else None

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        if senha_hash:
            cursor.execute(
                """
                UPDATE usuarios
                SET nome = ?, email = ?, senha_hash = ?
                WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1
                """,
                (nome, email, senha_hash, barbeiro_id),
            )
        else:
            cursor.execute(
                """
                UPDATE usuarios
                SET nome = ?, email = ?
                WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1
                """,
                (nome, email, barbeiro_id),
            )
        if cursor.rowcount == 0:
            conn.close()
            raise HTTPException(status_code=404, detail="Barbeiro ativo não encontrado.")
        conn.commit()
    except DB_INTEGRITY_ERRORS:
        conn.close()
        raise HTTPException(status_code=400, detail="Já existe um usuário com este e-mail.")

    conn.close()
    return {"mensagem": "Barbeiro atualizado com sucesso."}


@app.delete("/admin/barbeiros/{barbeiro_id}")
def excluir_barbeiro(barbeiro_id: int, _: None = Depends(exigir_admin)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        UPDATE usuarios
        SET ativo = 0
        WHERE id = ? AND funcao = 'barbeiro' AND ativo = 1
        """,
        (barbeiro_id,),
    )
    if cursor.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="Barbeiro ativo não encontrado.")
    conn.commit()
    conn.close()
    return {"mensagem": "Barbeiro excluído com sucesso."}


@app.post("/admin/missoes")
def criar_missao(dados: NovaMissao, _: None = Depends(exigir_admin)):
    validar_dados_missao(dados)

    conn = get_db_connection()
    cursor = conn.cursor()
    returning_id = " RETURNING id" if DATABASE_URL else ""
    cursor.execute(
        f"""
        INSERT INTO missoes (titulo, descricao, pontos, categoria, limite_diario, exige_evidencia, ativo)
        VALUES (?, ?, ?, ?, ?, ?, 1)
        {returning_id}
        """,
        (
            dados.titulo.strip(),
            dados.descricao.strip() if dados.descricao else None,
            dados.pontos,
            dados.categoria,
            dados.limite_diario,
            1 if dados.exige_evidencia else 0,
        ),
    )
    conn.commit()
    nova_id = cursor.fetchone()["id"] if DATABASE_URL else cursor.lastrowid
    conn.close()
    return {"mensagem": "Missão criada com sucesso!", "id": nova_id}


def validar_dados_missao(dados: NovaMissao):
    if not dados.titulo.strip():
        raise HTTPException(status_code=400, detail="O título da missão é obrigatório.")
    if dados.categoria not in ("sem_cliente", "com_cliente"):
        raise HTTPException(status_code=400, detail="Categoria deve ser 'sem_cliente' ou 'com_cliente'.")
    if dados.pontos <= 0 or dados.limite_diario <= 0:
        raise HTTPException(status_code=400, detail="Pontos e limite diário devem ser maiores que zero.")
    if dados.exige_evidencia not in (0, 1):
        raise HTTPException(status_code=400, detail="O campo de evidência deve ser 0 ou 1.")


@app.get("/admin/missoes")
def listar_missoes_admin(_: None = Depends(exigir_admin)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT id, titulo, descricao, pontos, categoria, limite_diario, exige_evidencia
        FROM missoes
        WHERE ativo = 1
        ORDER BY categoria, titulo
        """
    )
    missoes = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return missoes


@app.put("/admin/missoes/{missao_id}")
def atualizar_missao(
    missao_id: int,
    dados: NovaMissao,
    _: None = Depends(exigir_admin),
):
    validar_dados_missao(dados)
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        UPDATE missoes
        SET titulo = ?, descricao = ?, pontos = ?, categoria = ?,
            limite_diario = ?, exige_evidencia = ?
        WHERE id = ? AND ativo = 1
        """,
        (
            dados.titulo.strip(),
            dados.descricao.strip() if dados.descricao else None,
            dados.pontos,
            dados.categoria,
            dados.limite_diario,
            dados.exige_evidencia,
            missao_id,
        ),
    )
    if cursor.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="Missão ativa não encontrada.")
    conn.commit()
    conn.close()
    return {"mensagem": "Missão atualizada com sucesso."}


@app.delete("/admin/missoes/{missao_id}")
def excluir_missao(missao_id: int, _: None = Depends(exigir_admin)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE missoes SET ativo = 0 WHERE id = ? AND ativo = 1",
        (missao_id,),
    )
    if cursor.rowcount == 0:
        conn.close()
        raise HTTPException(status_code=404, detail="Missão ativa não encontrada.")
    conn.commit()
    conn.close()
    return {"mensagem": "Missão excluída com sucesso."}


@app.get("/admin/concluidos")
def listar_concluidos(_: None = Depends(exigir_admin)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            c.id,
            u.nome AS barbeiro_nome,
            m.titulo AS missao_titulo,
            m.categoria,
            c.pontos_ganhos,
            c.foto_evidencia_url,
            c.observacao,
            c.status,
            c.data_referencia,
            c.criado_em
        FROM concluidos c
        JOIN usuarios u ON u.id = c.barbeiro_id
        JOIN missoes m ON m.id = c.missao_id
        ORDER BY CASE WHEN c.status = 'pendente' THEN 0 ELSE 1 END, c.criado_em DESC, c.id DESC
        LIMIT 50
        """
    )
    registros = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return registros


@app.patch("/admin/concluidos/{conclusao_id}")
def revisar_conclusao(
    conclusao_id: int,
    dados: RevisaoConclusao,
    _: None = Depends(exigir_admin),
):
    if dados.status not in ("aprovado", "recusado"):
        raise HTTPException(status_code=400, detail="A revisão deve aprovar ou recusar a missão.")

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT status FROM concluidos WHERE id = ?", (conclusao_id,))
    registro = cursor.fetchone()
    if not registro:
        conn.close()
        raise HTTPException(status_code=404, detail="Conclusão não encontrada.")
    if registro["status"] != "pendente":
        conn.close()
        raise HTTPException(status_code=409, detail="Esta conclusão já foi revisada.")

    cursor.execute(
        "UPDATE concluidos SET status = ? WHERE id = ? AND status = 'pendente'",
        (dados.status, conclusao_id),
    )
    conn.commit()
    conn.close()
    return {"mensagem": "Revisão salva com sucesso.", "status": dados.status}