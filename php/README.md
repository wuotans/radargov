# RadarGov PHP / HostGator
PHP 8.2+, PDO MySQL, curl, iconv. Crie banco e usuário no cPanel, importe schema.sql no phpMyAdmin. Copie config.example.php para config.php e configure credenciais. Mantenha config.php, bootstrap.php e cron.php FORA do document root. Aponte o domínio para php/public (ou copie public para uma pasta pública e ajuste require do index.php para o caminho privado). Não publique schema nem credenciais.
Cron cPanel: ajuste /usr/local/bin/php e /home/USUARIO/radargov/php/cron.php conforme seu plano.
*/10 * * * * /usr/local/bin/php /home/USUARIO/radargov/php/cron.php collect
*/15 * * * * /usr/local/bin/php /home/USUARIO/radargov/php/cron.php match
*/10 7-10 * * 1-5 /usr/local/bin/php /home/USUARIO/radargov/php/cron.php digest
Verifique fuso e limites do plano. Configure webhook Asaas em https://DOMINIO/?p=webhook e template Meta pt_BR com três parâmetros: empresa, quantidade, URL. Use sandbox antes de cobrar. Admin: execute cron.php admin com ADMIN_EMAIL e ADMIN_PASSWORD no ambiente privado. Coleta paginada incremental; matching limitado às 3000 oportunidades recentes por empresa por ciclo. Não há leitura integral de PDF. Valide cobertura, segurança, recuperação de senha, consentimento e integrações antes de produção. Banco novo: não migra automaticamente dados SQLite.
