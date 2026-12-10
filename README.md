# RadarGov

SaaS multiempresa de monitoramento de licitações públicas, com captura do **PNCP**, matching por perfil empresarial, alertas diários via **WhatsApp Cloud API**, **Asaas** para recorrência e **Gemini** para resumos sob demanda.

![status](https://img.shields.io/badge/status-MVP%20funcional-f0b429)

## O que já existe

- Landing page responsiva, login e cadastro com senha Argon2.
- Sessão assinada, proteção CSRF de formulários e limitação básica de tentativas de login.
- Teste grátis de sete dias; controle de estado da assinatura.
- Cadastro de até cinco empresas no plano Empresarial (CNPJ opcional, BrasilAPI, CNAE informativo, região, palavras-chave e opt-in).
- Consulta paginada de licitações por modalidade no PNCP e persistência sem duplicação.
- Pontuação **heurística** de aderência por palavras-chave e UF, visível e auditável. O CNAE é exibido, mas não compõe a pontuação nesta versão.
- Dashboard com pesquisa, favoritos e filtro de relevância; detalhe com link oficial.
- Resumo de oportunidade via Gemini, sob demanda, com armazenamento em cache.
- Assinatura recorrente no Asaas e webhook autenticado/idempotente.
- Disparo diário de WhatsApp por template aprovado, com consentimento e registro.
- Painel administrativo com indicadores e fluxo de CI.

**Não é um sistema de licitação eletrônica nem substitui avaliação dos editais.** Não fornece garantia de participação, elegibilidade ou vitória. A pontuação é de compatibilidade textual, não uma avaliação jurídica.

## 1. Instalação local (Ubuntu, sem Docker)

Requer Python 3.11+.

`\`\`bash
git clone https://github.com/wuotans/radargov.git
cd radargov
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
\`\`\`

Copie o segredo gerado para \`SESSION_SECRET\` em \`.env\`, configure uma senha exclusiva para \`CRON_TOKEN\` (reservado para extensões futuras), e ajuste as demais variáveis. Para desenvolvimento, \`DATABASE_URL=sqlite:///./radargov.db\`.

\`\`\`bash
set -a; source .env; set +a
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
\`\`\`

Acesse http://localhost:8000 e cadastre uma conta. Depois configure o CNPJ, serviços e WhatsApp no painel.

## 2. Coleta de licitações do PNCP

\`\`\`bash
source .venv/bin/activate
set -a; source .env; set +a
python -m app.jobs collect
\`\`\`

A coleta percorre as modalidades configuradas em \`PNCP_MODALITIES\` (inicialmente 6,4,8,9), nos dois últimos dias, limitada a dez páginas por modalidade. Ajuste os limites ao crescer a operação. O PNCP pode aplicar limites e ficar temporariamente indisponível; confira os logs.

O algoritmo heurístico atribui pontuação com base em expressões configuradas e UF. Comece com frases **específicas**, separadas por vírgulas: \`desenvolvimento de software, sistema web, portal institucional\`. Não interprete o valor como chance de ganhar.

## 3. WhatsApp

Configure na Meta Developers uma WhatsApp Business Cloud API com número cadastrado, token e template **aprovado** com idioma \`pt_BR\` e três variáveis de texto na ordem:

1. Nome da empresa
2. Quantidade de oportunidades
3. URL do painel

Configure \`WHATSAPP_TOKEN\`, \`WHATSAPP_PHONE_NUMBER_ID\`, \`WHATSAPP_TEMPLATE\`, \`WHATSAPP_GRAPH_VERSION\` e \`BASE_URL\` em HTTPS. O formulário exige consentimento explícito e permite revogação desmarcando a caixa.

\`\`\`bash
python -m app.jobs digest
\`\`\`

Envios dependem de assinatura ativa ou teste válido, consentimento e novas oportunidades. O sistema evita envios duplicados por empresa/dia quando um envio teve sucesso. Em erros de rede após a Meta aceitar uma mensagem, uma reexecução ainda pode gerar uma duplicata: produção exige tratamento de mensagens em estado pendente.

### Agendamento com cron

Exemplo usando o fuso \`America/Cuiaba\` (verifique suporte do seu cron a \`CRON_TZ\`):

\`\`\`cron
CRON_TZ=America/Cuiaba
0 */3 * * * cd /opt/radargov && . .venv/bin/activate && set -a && . ./.env && set +a && python -m app.jobs collect >> /var/log/radargov-collect.log 2>&1
30 7 * * 1-5 cd /opt/radargov && . .venv/bin/activate && set -a && . ./.env && set +a && python -m app.jobs digest >> /var/log/radargov-digest.log 2>&1
\`\`\`

Ao usar cron, configure rotação dos logs, métricas e alertas.

## 4. Assinaturas Asaas

1. Crie uma conta Asaas e inicie em **sandbox**.
2. Configure \`ASAAS_API_KEY\`, \`ASAAS_BASE_URL\` e \`ASAAS_WEBHOOK_TOKEN\`.
3. No Asaas, cadastre a URL pública \`https://SEU-DOMINIO/webhooks/asaas\` e o mesmo token de autenticação.
4. Eventos de pagamento confirmados/recebidos ativam o plano. Eventos de atraso ou estorno suspendem. Webhook autentica o cabeçalho \`asaas-access-token\`.
5. **Antes de cobrar clientes reais**, valide com a conta sandbox o fluxo da primeira fatura, os webhooks e o cancelamento recorrente. A interface permite cancelar pelo Asaas e consultar a primeira fatura quando a API a disponibiliza. Atualização de plano e política de reembolso exigem definição e testes adicionais.

**Nunca** marque assinaturas como pagas pela resposta do navegador.

## 5. IA

Defina \`GEMINI_API_KEY\` e \`GEMINI_MODEL\`. O botão de análise consulta a API e armazena o resumo. Esta versão **não faz download nem leitura completa do PDF do edital**: resume somente os campos de objeto e órgão coletados. Para recomendações documentais ou jurídicas, é necessário extrair e validar o PDF e citar os trechos.

## 6. VPS Ubuntu / produção

- Configure PostgreSQL em \`DATABASE_URL=postgresql+psycopg://usuario:senha@host:5432/radargov\`, TLS na frente do app via Nginx, \`COOKIE_SECURE=true\`, \`BASE_URL=https://...\` e segredo aleatório.
- Não exponha a porta interna do Uvicorn à internet. Use usuário de serviço sem root.
- Configure systemd (exemplo em \`deploy/radargov.service\`), backups, monitoramento, limites de requisições no proxy e atualização de dependências.
- Para promoção a produção, adicione migrações Alembic, autenticação de e-mail, recuperação de senha, proteção de login distribuída, painel de gestão de planos e cancelamento e regras de cobertura/testes de integração.
- O administrador pode ser provisionado com o script \`python -m app.manage create-admin\` e variáveis \`ADMIN_EMAIL\` e \`ADMIN_INITIAL_PASSWORD\`. Não deixe a senha inicial no histórico de comandos nem em repositório.

## 7. Verificações

\`\`\`bash
python -m compileall -q app
python -m pytest -q
\`\`\`

CI está configurado em \`.github/workflows/ci.yml\`.

## Privacidade e regras

- Observe a LGPD: finalidades, retenção, termos, privacidade, exclusão de dados e canal de atendimento.
- Verifique regras comerciais dos provedores e templates aprovados na Meta.
- CNPJs e descrições de compras públicas são dados públicos; números de telefone, e-mails e hábitos de uso do cliente não são.
- Não grave tokens, segredos, senhas ou dados de cartão em logs ou no repositório.

## Arquitetura

\`\`\`
app/main.py       FastAPI + SQLAlchemy + rotas
app/services.py   PNCP, BrasilAPI, WhatsApp, Asaas e Gemini
app/jobs.py       coleta, correspondência e envio diário
templates/        site e telas do painel
static/style.css  design responsivo
deploy/           exemplo de serviço systemd
tests/            testes automatizados
\`\`\`
