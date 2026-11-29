# Item 19 — voz/vídeo em tempo real e federação (projeto, não implementado)

**Estado:** apenas projeto. Nenhum código, opção de linha de comando, campo de
protocolo ou mudança de esquema foi adicionado neste branch. Os itens 11–18 do
P2 são entregues separadamente; este documento registra decisões e perguntas
em aberto para uma implementação futura.

## Por que separar

O que existe hoje já cobre áudio **assíncrono** (mensagens de voz mascaradas,
Opus mono 16 kHz, enviadas pelo relay como blobs cifrados) e transferência de
arquivos **P2P sob demanda**. Chamadas em tempo real e federação não são
extensões triviais desses caminhos: exigem negociação de capacidades, gestão de
chaves de mídia, limites de banda e — no caso da federação — uma decisão sobre
qual metadado o servidor local passa a ver. Por isso ficam fora do P2 e não
devem ser entrelaçadas com as correções de privacidade já revisadas.

Princípios herdados do restante do projeto e que qualquer implementação
precisa preservar:

1. O servidor não lê conteúdo nem metadados de conversa (thread, busca,
   digitação e destinatário de DM já viajam dentro de `body` cifrado).
2. A identidade Ed25519 do nick é a única âncora de confiança; dispositivos e
   2FA são opcionais e **nunca** a substituem. O pin TOFU dos peers permanece.
3. Nada é ativado por padrão sem consentimento explícito; clientes antigos
   continuam funcionando e simplesmente não oferecem o recurso.
4. Nenhum novo campo em claro no envelope: negociação por `caps` e detalhes
   dentro do `body` cifrado.

---

## Parte A — chamadas de voz e vídeo em tempo real

### Objetivo

Uma chamada entre duas pessoas (DM) e uma sala de voz/vídeo num canal, com o
mesmo nível de sigilo das mensagens: o servidor encaminha pacotes opacos e não
sabe quem fala, o que é dito nem se há vídeo.

### Sinalização

- A oferta de chamada é um evento novo **dentro do envelope cifrado** (por
  exemplo `{"k":"call","action":"invite",...}`), com os mesmos limites de
  tamanho e TTL das mensagens. Não há campo novo no cabeçalho do frame.
- A negociação usa o mecanismo de `caps` já existente: o cliente anuncia
  `media` em `CLIENT_CAPS`, o servidor anuncia `media` em `CAPS` apenas quando
  o operador habilitou o relay de mídia. Sem a cap, o comando `/call` responde
  com erro claro e não envia nada.
- O aceite é explícito por chamada (`/call accept <id>`), como em `/accept` de
  arquivos. Sem aceite, nenhum pacote de mídia trafega.
- O anfitrião da sala de canal é o dono do canal; a permissão de falar segue
  as regras de `/voice` existentes, mas a decisão é aplicada pelo cliente.

### Identidade e chaves de mídia

- Cada participante publica, **dentro do envelope cifrado e assinado pela
  chave Ed25519 do nick**, um `fingerprint` do certificado DTLS efêmero gerado
  para a chamada. O peer só aceita o fluxo se esse valor bater com o pin TOFU
  do nick; troca inesperada é tratada como troca de chave (bloqueio + aviso),
  nunca como aceite silencioso.
- Em DMs, a chave de mídia é derivada por HKDF-SHA256 da raiz já estabelecida
  pelo Double Ratchet, com contexto explícito (`"crptochat/media/v1"`, nick
  local, nick remoto, identificador da chamada). Como a raiz avança por
  mensagem, a chamada herda sigilo perfeito para frente e não pode ser regravada depois.
- Em canais, usar o mesmo modelo de *sender key* do texto: cada membro tem uma
  cadeia de mídia entregue aos demais em envelopes par a par. Quem entra depois
  não decodifica o que já passou; quando alguém sai, todas as cadeias são
  trocadas. Um `key_id` curto acompanha cada pacote para escolher a chave.
- O conteúdo RTP viaja por SRTP (ou SFrame em WebRTC), com verificação de
  sequência e janela de replay. Nenhuma chave de mídia passa pelo servidor em
  claro: ele repete bytes opacos, exatamente como faz com arquivos.

### Transporte e privacidade de rede

- **Padrão: relay.** A mídia é transportada por um canal de dados WebRTC cujo
  par termina no próprio relay do servidor, sobre a conexão TLS existente.
  Assim, como acontece com mensagens de voz, nenhum participante descobre o IP
  do outro, e o servidor vê apenas tamanho/tempo de pacotes.
- **Opcional: direto.** ICE direto (com STUN/TURN) melhora latência em rede
  local, mas revela endereços entre os participantes. Só pode ser ligado por
  escolha explícita na chamada (`/call direct`), com o mesmo aviso usado em
  `/send arquivo --p2p`. Nunca é o padrão e não é herdado de chamadas
  anteriores.
- Pacotes de mídia recebem enchimento até tamanho fixo e bitrate constante
  configurável, para que o relay não infira falas e silêncios pela variação de
  tamanho. Vídeo usa resolução/framerate fixos por faixa acordada.
- O áudio continua passando pelo pipeline de `/voicemask` **antes** da
  codificação; falha no processamento encerra a chamada sem enviar áudio
  original (falha fechada, como no áudio assíncrono).

### Operação e limites

Novos limites no console (`ratelimit`), todos desligados até o operador
configurar: `media_max_kbps`, `media_burst_kb`, `media_concurrent`,
`media_max_seconds`. O cliente aborta a chamada quando o limite é atingido;
o servidor nunca armazena mídia em disco. A expiração por TTL da conversa ou
do canal encerra a chamada imediatamente.

### Cliente web

A chamada não pode rodar dentro do xterm.js: precisa de uma superfície própria
na página (`getUserMedia`/`RTCPeerConnection`) e de permissão do navegador.
Isso entra depois do login, sem voltar a colocar WebRTC no caminho crítico da
tela de entrada — respeitando a decisão já tomada no P0 de só carregar o
terminal após o login.

### Fora de escopo

Gravação de chamadas, transcrição, detecção de voz, envio de mídia para
terceiros e "recuperação" de chamada por outro dispositivo. Nada disso entra
sem um documento de ameaças separado.

---

## Parte B — federação entre servidores

### Objetivo

Permitir que `alice@servidor-a` e `bob@servidor-b` troquem mensagens sem
criar uma identidade nova, sem expor chaves privadas e sem que um servidor
terceiro leia o conteúdo.

### Identidade

- O dono da identidade continua sendo a chave Ed25519 do nick, com o mesmo
  formato de assinatura usado no login e nas mensagens de canal. Não há
  autoridade certificadora nem registro global de nicks.
- Nomes federados são escritos `nick@dominio` **dentro do payload cifrado**. O
  domínio não altera o nick local, a senha da chave nem o pin TOFU: um nick
  local mantém a fingerprint de sempre perante os seus peers locais.
- Cada cliente guarda pins TOFU separados por par `(nick, domínio)`. A
  primeira troca pergunta antes de fixar, como hoje; uma mudança de chave
  bloqueia a conversa até confirmação explícita.

### Transporte entre servidores

- Conexões saem apenas para domínios numa lista de permissões configurada
  pelo operador (`federation_domains`), com TLS 1.3 e fingerprint fixada no
  primeiro contato, no mesmo espírito de `--require-pin`. Federação é
  desligada por padrão; não há descoberta automática nem aceite de
  conexões arbitrárias.
- O que trafega entre servidores são envelopes opacos com: uma etiqueta de
  roteamento opaca, ids de sequência, TTL e um MAC HMAC-SHA256 com chave
  compartilhada pelo par de servidores. O conteúdo, o thread, a busca, a
  digitação e os destinatários finais permanecem cifrados de ponta a ponta.
- A etiqueta de roteamento pode ser o domínio em claro ou um pseudônimo
  acordado. A primeira versão usa domínio em claro e **assume** que o
  servidor de origem aprende para onde a mensagem vai; isso é metadado e
  precisa ser dito explicitamente na documentação de privacidade. Uma versão
  posterior pode embrulhar o destino em camadas (onion) se esse metadado for
  inaceitável — não prometer anonimato de destino na primeira entrega.
- Filas são limitadas por domínio (bytes, mensagens e idade). Duplicatas são
  descartadas pela sequência; mensagens vencidas são apagadas sem entrega.
  Nenhum servidor guarda o histórico da conversa.

### Entrega e presença

- Presença é um anúncio assinado pelo nick com validade curta, distribuído
  pelo servidor local ao par federado. A presença não revela endereço IP,
  dispositivo nem horário de conexão além do necessário para rotear.
- Canais privados federados exigem que a senha do canal continue **fora** do
  servidor: o token de acesso e a chave de embrulho são distribuídos pelos
  participantes em envelopes par a par, exatamente como no canal local.
- Clientes antigos ignoram nomes com `@` e não oferecem a opção de conversar;
  nada muda para contas locais.

### Abuso e moderação

- Banimento continua sendo decisão **local**: cada servidor aplica as suas
  regras. Um servidor pode parar de encaminhar envelopes de outro domínio,
  mas não pode apagar a identidade de um nick nem forçar um cliente a aceitar
  chave nova.
- Limites por domínio e por nick remoto protegem contra inundação. Spam cifrado
  não pode ser filtrado por conteúdo; a defesa é quota, bloqueio de remetente
  e saída da conversa.

### Fases sugeridas

1. **Documentação de ameaças** (este arquivo), revisão de privacidade e
   decisão sobre aceitar o vazamento do domínio de destino.
2. DM federada entre dois servidores com lista de permissões, pins e limites.
3. Presença e canais federados, com chaves de canal distribuídas de ponta a
   ponta.
4. Chamadas em tempo real entre servidores federation, reaproveitando o relay
   opaco da Parte A.
5. Onion de roteamento, apenas se a fase 1 exigir ocultar o destino.

Cada fase precisa de testes de interoperabilidade com um servidor antigo e de
uma verificação explícita de que nenhum campo novo aparece em claro no fio.
