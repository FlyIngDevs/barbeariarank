# Publicar no Render

1. Envie o projeto para um repositório Git e crie um Blueprint no Render apontando para ele.
2. O Render usará `render.yaml` para criar o serviço web e o Persistent Disk em `/var/data`.
3. Informe uma senha forte para `ADMIN_PASSWORD` quando o Render solicitar. `ADMIN_SESSION_SECRET` será gerado automaticamente.
4. Aguarde o serviço ficar saudável em `/health` e acesse `/admin` para entrar como gestor.
5. No painel do gestor, defina uma senha para cada barbeiro antes de liberar o acesso.

O SQLite e os arquivos enviados ficam no Persistent Disk. Mantenha apenas uma instância do serviço: esse armazenamento não deve ser compartilhado por várias instâncias. Faça cópias de segurança periódicas em outro local; o disco persistente não substitui um backup.

O primeiro deploy cria um banco novo e insere os dados iniciais de `database/seed.sql`. O banco local `database/barbearia.db` e a pasta `uploads` não são copiados automaticamente para o Render. Se precisar preservar dados existentes, importe-os para o disco persistente antes de usar o serviço em produção.
