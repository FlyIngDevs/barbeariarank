-- Senhas iniciais temporárias: o gestor deve definir uma senha no painel antes do primeiro login.
INSERT INTO usuarios (nome, email, senha_hash, funcao, avatar_url) VALUES
('Gestor Barbearia', 'gestor@barbearia.com', 'hash_temporario_admin', 'admin', NULL),
('Lucas Barber', 'lucas@barbearia.com', 'hash_temporario_1', 'barbeiro', NULL),
('Rafael Navalha', 'rafael@barbearia.com', 'hash_temporario_2', 'barbeiro', NULL),
('Diego Fade', 'diego@barbearia.com', 'hash_temporario_3', 'barbeiro', NULL)
ON CONFLICT (email) DO NOTHING;

-- Missões: SEM CLIENTE (cadeira vazia)
INSERT INTO missoes (titulo, descricao, pontos, categoria, limite_diario, exige_evidencia) VALUES
('Postar Reels ou Story no espaço', 'Gravar e publicar um conteúdo curto mostrando o ambiente, ferramentas ou técnica.', 10, 'sem_cliente', 1, 1),
('Interagir nas redes sociais', 'Responder comentários, DMs ou interagir com seguidores no Instagram ou WhatsApp.', 5, 'sem_cliente', 2, 1),
('Ativar clientes sumidos', 'Enviar mensagem personalizada para clientes que não agendam há mais de 30 dias.', 10, 'sem_cliente', 3, 1);

-- Missões: COM CLIENTE (cadeira cheia)
INSERT INTO missoes (titulo, descricao, pontos, categoria, limite_diario, exige_evidencia) VALUES
('Selfie com o cliente após o corte', 'Registrar foto com o cliente satisfeito ao final do atendimento.', 15, 'com_cliente', 3, 1),
('Cliente marcou a barbearia', 'Incentivar o cliente a publicar e marcar o perfil da barbearia nos Stories.', 20, 'com_cliente', 2, 1),
('Avaliação no Google', 'Pedir para o cliente deixar avaliação no Google após o atendimento.', 25, 'com_cliente', 2, 1);