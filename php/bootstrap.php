<?php
declare(strict_types=1);
date_default_timezone_set('America/Cuiaba');
$config=require __DIR__.'/config.php';
$db=new PDO($config['dsn'],$config['db_user'],$config['db_password'],[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC,PDO::ATTR_EMULATE_PREPARES=>false]);
function q($sql,$args=[]){global $db;$s=$db->prepare($sql);$s->execute($args);return $s;}
function one($sql,$args=[]){return q($sql,$args)->fetch()?:null;}
function e($s){return htmlspecialchars((string)$s,ENT_QUOTES,'UTF-8');}
function api($url,$method='GET',$data=null,$headers=[]){$c=curl_init($url);curl_setopt_array($c,[CURLOPT_RETURNTRANSFER=>true,CURLOPT_TIMEOUT=>25,CURLOPT_CONNECTTIMEOUT=>8,CURLOPT_CUSTOMREQUEST=>$method,CURLOPT_HTTPHEADER=>array_merge(['Accept: application/json','Content-Type: application/json','User-Agent: RadarGov/1.0'],$headers)]);if($data!==null)curl_setopt($c,CURLOPT_POSTFIELDS,json_encode($data,JSON_THROW_ON_ERROR));$body=curl_exec($c);$code=curl_getinfo($c,CURLINFO_RESPONSE_CODE);curl_close($c);if($body===false||$code<200||$code>=300)throw new RuntimeException('API HTTP '.$code);return $body===''?[]:json_decode($body,true,512,JSON_THROW_ON_ERROR);}
function asaas($path,$method='GET',$data=null){global $config;if(!$config['asaas_key'])throw new RuntimeException('Asaas não configurado');return api($config['asaas_url'].$path,$method,$data,['access_token: '.$config['asaas_key']]);}
function active($u){return $u&&($u['status']==='active'||($u['status']==='trial'&&$u['trial_until']>=date('Y-m-d')));}
function norm($s){return strtolower(iconv('UTF-8','ASCII//TRANSLIT//IGNORE',(string)$s)?:'');}
function score($c,$o){$n=0;foreach(array_unique(explode(',',norm($c['keywords']))) as $w){$w=trim($w);if(strlen($w)>=3&&str_contains(norm($o['title']),$w))$n++;}return $n?min(100,min(85,45+17*$n)+($c['uf']&&$c['uf']===$o['uf']?15:0)):0;}
function matchOne($c,$o){$s=score($c,$o);q('INSERT INTO matches(company_id,opportunity_id,score) VALUES(?,?,?) ON DUPLICATE KEY UPDATE score=VALUES(score)',[$c['id'],$o['id'],$s]);}
function cnpjValid($n){if(!preg_match('/^\d{14}$/',$n)||preg_match('/^(\d)\1{13}$/',$n))return false;foreach([12,13] as $len){$sum=0;$w=$len-7;for($i=0;$i<$len;$i++){$sum+=(int)$n[$i]*$w;if(--$w<2)$w=9;}$r=$sum%11;if((int)$n[$len]!==($r<2?0:11-$r))return false;}return true;}
