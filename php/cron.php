<?php
if(PHP_SAPI!=='cli'){http_response_code(404);exit;}
require __DIR__.'/bootstrap.php';
$job=$argv[1]??'';if(!in_array($job,['collect','digest','match','admin'],true))exit("Uso: collect|match|digest|admin\n");
if(!one('SELECT GET_LOCK(?,0) AS acquired',['radargov_'.$job])['acquired'])exit;
try{
if($job==='collect'){
$state=one("SELECT value FROM job_state WHERE name='pncp'");[$day,$mi,$page]=explode(':',$state['value']??date('Ymd',strtotime('-1 day')).':0:1');$mods=[6,4,8,9];$mi=(int)$mi;$page=(int)$page;
for($i=0;$i<3;$i++){
$url='https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao?'.http_build_query(['dataInicial'=>$day,'dataFinal'=>$day,'codigoModalidadeContratacao'=>$mods[$mi],'pagina'=>$page,'tamanhoPagina'=>50]);
$d=api($url);foreach($d['data']??[] as $r){$ref=$r['numeroControlePNCP']??'';if(!preg_match('~^(\d{14})-\d+-(\d+)/(\d{4})$~',$ref,$m))continue;$deadline=$r['dataEncerramentoProposta']??null;
q('INSERT INTO opportunities(ref,title,agency,uf,city,published,deadline,value,url) VALUES(?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE title=VALUES(title),deadline=VALUES(deadline),value=VALUES(value)',[$ref,$r['objetoCompra']??'',$r['orgaoEntidade']['razaoSocial']??'',$r['unidadeOrgao']['ufSigla']??'',$r['unidadeOrgao']['municipioNome']??'',substr($r['dataPublicacaoPncp']??date('Y-m-d'),0,10),$deadline?str_replace('T',' ',substr($deadline,0,19)):null,$r['valorTotalEstimado']??0,"https://pncp.gov.br/app/editais/$m[1]/$m[3]/$m[2]"]);}
if($page<(int)($d['totalPaginas']??1))$page++;else{$page=1;if(++$mi>=count($mods)){$mi=0;$day=$day<date('Ymd')?date('Ymd',strtotime($day.' +1 day')):date('Ymd',strtotime('-1 day'));}}
q("INSERT INTO job_state VALUES('pncp',?) ON DUPLICATE KEY UPDATE value=VALUES(value)",["$day:$mi:$page"]);
}}
if($job==='match'){
$state=one("SELECT value FROM job_state WHERE name='match'");$last=(int)($state['value']??0);$cs=q('SELECT * FROM companies WHERE id>? ORDER BY id LIMIT 5',[$last])->fetchAll();if(!$cs){q("INSERT INTO job_state VALUES('match','0') ON DUPLICATE KEY UPDATE value='0'");}else{foreach($cs as $c){foreach(q('SELECT * FROM opportunities WHERE deadline>=NOW() OR (deadline IS NULL AND published>=CURDATE()-INTERVAL 7 DAY) ORDER BY id DESC LIMIT 3000') as $o)matchOne($c,$o);$last=$c['id'];}q("INSERT INTO job_state VALUES('match',?) ON DUPLICATE KEY UPDATE value=VALUES(value)",[$last]);}}
if($job==='digest'){
if(!$config['wa_token'])throw new RuntimeException('WhatsApp não configurado');
foreach(q("SELECT c.*,u.status,u.trial_until FROM companies c JOIN users u ON u.id=c.user_id WHERE c.opt_in=1 AND NOT EXISTS(SELECT 1 FROM dispatches d WHERE d.company_id=c.id AND d.day=CURDATE()) LIMIT 30") as $c){if(!active($c))continue;$n=one('SELECT COUNT(*) n FROM matches m JOIN opportunities o ON o.id=m.opportunity_id WHERE m.company_id=? AND m.score>=? AND o.published>=CURDATE()-INTERVAL 3 DAY AND (o.deadline IS NULL OR o.deadline>=NOW())',[$c['id'],$c['min_score']])['n'];if(!$n)continue;q("INSERT INTO dispatches VALUES(?,CURDATE(),'pending')",[$c['id']]);try{api('https://graph.facebook.com/'.$config['wa_version'].'/'.$config['wa_phone'].'/messages','POST',['messaging_product'=>'whatsapp','to'=>$c['phone'],'type'=>'template','template'=>['name'=>$config['wa_template'],'language'=>['code'=>'pt_BR'],'components'=>[['type'=>'body','parameters'=>array_map(fn($x)=>['type'=>'text','text'=>(string)$x],[$c['name'],$n,$config['base_url']])]]]],['Authorization: Bearer '.$config['wa_token']]);q("UPDATE dispatches SET status='sent' WHERE company_id=? AND day=CURDATE()",[$c['id']]);}catch(Throwable $ex){error_log('Falha de envio empresa '.$c['id']);}}}
if($job==='admin'){$email=getenv('ADMIN_EMAIL');$pass=getenv('ADMIN_PASSWORD');if(!filter_var($email,FILTER_VALIDATE_EMAIL)||strlen($pass?:'')<14)throw new RuntimeException('Defina ADMIN_EMAIL e ADMIN_PASSWORD');q("INSERT INTO users(name,email,password,role,status,trial_until) VALUES('Administrador',?,?,'admin','active',CURDATE())",[$email,password_hash($pass,PASSWORD_DEFAULT)]);}
}finally{q('SELECT RELEASE_LOCK(?)',['radargov_'.$job]);}
