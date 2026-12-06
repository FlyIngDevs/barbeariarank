PRAGMA foreign_keys = ON;

-- 1. Barbeiros e gestores
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome VARCHAR(100) NOT NULL,
    email VARCHAR(100) NOT NULL UNIQUE,
    senha_hash VARCHAR(255) NOT NULL,
    funcao VARCHAR(20) NOT NULL DEFAULT 'barbeiro' CHECK (funcao IN ('barbeiro', 'admin')),
    avatar_url TEXT,
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)),
    criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. Missões diárias (sem_cliente vs com_cliente)
CREATE TABLE IF NOT EXISTS missoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo VARCHAR(150) NOT NULL,
    descricao TEXT,
    pontos INTEGER NOT NULL CHECK (pontos > 0),
    categoria VARCHAR(20) NOT NULL CHECK (categoria IN ('sem_cliente', 'com_cliente')),
    limite_diario INTEGER NOT NULL DEFAULT 1 CHECK (limite_diario > 0),
    exige_evidencia INTEGER NOT NULL DEFAULT 1 CHECK (exige_evidencia IN (0, 1)),
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1))
);

-- 3. Registro de missões concluídas
CREATE TABLE IF NOT EXISTS concluidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    barbeiro_id INTEGER NOT NULL,
    missao_id INTEGER NOT NULL,
    pontos_ganhos INTEGER NOT NULL CHECK (pontos_ganhos > 0),
    foto_evidencia_url TEXT,
    observacao TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'aprovado' CHECK (status IN ('pendente', 'aprovado', 'recusado')),
    data_referencia DATE NOT NULL DEFAULT (DATE('now', 'localtime')),
    criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (barbeiro_id) REFERENCES usuarios(id),
    FOREIGN KEY (missao_id) REFERENCES missoes(id)
);

-- Índices para performance de ranking e limite diário
CREATE INDEX IF NOT EXISTS idx_concluidos_barbeiro_data
    ON concluidos(barbeiro_id, data_referencia);

CREATE INDEX IF NOT EXISTS idx_concluidos_missao_barbeiro_data
    ON concluidos(barbeiro_id, missao_id, data_referencia);

CREATE INDEX IF NOT EXISTS idx_concluidos_status
    ON concluidos(status);

CREATE TABLE IF NOT EXISTS registros_diarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    barbeiro_id INTEGER NOT NULL,
    data_referencia DATE NOT NULL,
    clientes_atendidos INTEGER NOT NULL DEFAULT 0 CHECK (clientes_atendidos >= 0),
    produtos_vendidos INTEGER NOT NULL DEFAULT 0 CHECK (produtos_vendidos >= 0),
    servicos_extras INTEGER NOT NULL DEFAULT 0 CHECK (servicos_extras >= 0),
    criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (barbeiro_id) REFERENCES usuarios(id),
    UNIQUE (barbeiro_id, data_referencia)
);

CREATE INDEX IF NOT EXISTS idx_registros_barbeiro_data
    ON registros_diarios(barbeiro_id, data_referencia);

CREATE TABLE IF NOT EXISTS campanhas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome VARCHAR(120) NOT NULL,
    data_inicio DATE NOT NULL,
    data_fim DATE NOT NULL,
    criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (data_fim >= data_inicio)
);

CREATE TABLE IF NOT EXISTS configuracoes (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);