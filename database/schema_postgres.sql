CREATE TABLE IF NOT EXISTS usuarios (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(100) NOT NULL,
    email VARCHAR(100) NOT NULL UNIQUE,
    senha_hash VARCHAR(255) NOT NULL,
    funcao VARCHAR(20) NOT NULL DEFAULT 'barbeiro' CHECK (funcao IN ('barbeiro', 'admin')),
    avatar_url TEXT,
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1)),
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS missoes (
    id SERIAL PRIMARY KEY,
    titulo VARCHAR(150) NOT NULL,
    descricao TEXT,
    pontos INTEGER NOT NULL CHECK (pontos > 0),
    categoria VARCHAR(20) NOT NULL CHECK (categoria IN ('sem_cliente', 'com_cliente')),
    limite_diario INTEGER NOT NULL DEFAULT 1 CHECK (limite_diario > 0),
    exige_evidencia INTEGER NOT NULL DEFAULT 1 CHECK (exige_evidencia IN (0, 1)),
    ativo INTEGER NOT NULL DEFAULT 1 CHECK (ativo IN (0, 1))
);

CREATE TABLE IF NOT EXISTS concluidos (
    id SERIAL PRIMARY KEY,
    barbeiro_id INTEGER NOT NULL REFERENCES usuarios(id),
    missao_id INTEGER NOT NULL REFERENCES missoes(id),
    pontos_ganhos INTEGER NOT NULL CHECK (pontos_ganhos > 0),
    foto_evidencia_url TEXT,
    observacao TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'aprovado' CHECK (status IN ('pendente', 'aprovado', 'recusado')),
    data_referencia DATE NOT NULL DEFAULT CURRENT_DATE,
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_concluidos_barbeiro_data
    ON concluidos(barbeiro_id, data_referencia);

CREATE INDEX IF NOT EXISTS idx_concluidos_missao_barbeiro_data
    ON concluidos(barbeiro_id, missao_id, data_referencia);

CREATE INDEX IF NOT EXISTS idx_concluidos_status
    ON concluidos(status);

CREATE TABLE IF NOT EXISTS registros_diarios (
    id SERIAL PRIMARY KEY,
    barbeiro_id INTEGER NOT NULL REFERENCES usuarios(id),
    data_referencia DATE NOT NULL,
    clientes_atendidos INTEGER NOT NULL DEFAULT 0 CHECK (clientes_atendidos >= 0),
    produtos_vendidos INTEGER NOT NULL DEFAULT 0 CHECK (produtos_vendidos >= 0),
    servicos_extras INTEGER NOT NULL DEFAULT 0 CHECK (servicos_extras >= 0),
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (barbeiro_id, data_referencia)
);

CREATE INDEX IF NOT EXISTS idx_registros_barbeiro_data
    ON registros_diarios(barbeiro_id, data_referencia);

CREATE TABLE IF NOT EXISTS campanhas (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(120) NOT NULL,
    data_inicio DATE NOT NULL,
    data_fim DATE NOT NULL,
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (data_fim >= data_inicio)
);

CREATE TABLE IF NOT EXISTS configuracoes (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
