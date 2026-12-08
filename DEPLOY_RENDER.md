# Publicar no Render

1. Envie o projeto para um repositório Git e crie um Blueprint no Render apontando para ele.
2. Crie um banco PostgreSQL no Render e configure `DATABASE_URL` nas variáveis do serviço com a URL interna de conexão. Se `DATABASE_URL` não estiver definida, a aplicação usa SQLite.
3. Configure `ADMIN_PASSWORD` com uma senha forte; `ADMIN_SESSION_SECRET` será gerado automaticamente.
4. Para usar S3, configure `S3_BUCKET`, `S3_REGION` e credenciais AWS (`AWS_ACCESS_KEY_ID` e `AWS_SECRET_ACCESS_KEY`) nas variáveis do serviço. Para S3 compatível, informe também `S3_ENDPOINT_URL`. Sem `S3_BUCKET`, uploads continuam no disco local.
5. Configure `S3_PUBLIC_BASE_URL` para a base pública/CDN dos objetos em `public/`. O bucket ou CDN deve permitir leitura pública apenas desses objetos; evidências são gravadas sob `evidence/` e continuam sendo servidas pela rota autenticada da aplicação.
6. Aguarde o serviço ficar saudável em `/health` e acesse `/admin` para entrar como gestor.
7. No painel do gestor, defina uma senha para cada barbeiro antes de liberar o acesso.

O Persistent Disk em `/var/data` permanece configurado para SQLite e uploads locais. Com PostgreSQL e S3 configurados, os dados principais e novas imagens usam esses serviços externos. Faça cópias de segurança periódicas do PostgreSQL e do bucket; disco persistente não substitui backup.

No primeiro deploy, o app cria as tabelas necessárias no PostgreSQL e insere os dados iniciais de `database/seed.sql` se a tabela `usuarios` ainda não existir. O banco SQLite local e a pasta `uploads` não são copiados automaticamente para o Render ou PostgreSQL/S3. Planeje e valide a migração de dados e imagens antes de apontar usuários para a nova instalação.

Não versionar credenciais. O arquivo `.env.example` lista as variáveis esperadas; use as variáveis de ambiente do Render para valores e segredos reais.
