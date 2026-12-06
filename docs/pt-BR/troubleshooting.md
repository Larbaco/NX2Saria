<!-- translation: lang=pt-BR source=docs/troubleshooting.md source-hash=85806471e41330c6f73f231b4dba765ab843d1b7 reviewed=no -->
<!-- languages -->
[English](../troubleshooting.md) · **Português (Brasil)** · [Русский](../ru/troubleshooting.md) · [简体中文](../zh-Hans/troubleshooting.md)

> Tradução da [versão em inglês](../troubleshooting.md). Se as duas divergirem, vale a versão em inglês.
>
> Esta tradução ainda não foi revisada por um falante nativo. Correções são bem-vindas no [rastreador de issues](https://github.com/Larbaco/NX2Saria/issues).
<!-- /languages -->

# Solução de problemas

Procure abaixo o que você está vendo. Cada parte diz o que conferir, a linha do log do jogo que mostra o problema, a configuração que ajuda e quando abrir uma issue. [Problemas conhecidos](known-issues.md) lista os problemas da versão atual que já conhecemos, com o que os evita: olhe lá também. O [guia do Steam Deck](steam-deck.md) traz o que é próprio do Deck.

## Os logs

- **O log do jogo** é `logs\nx2saria.log` na pasta do jogo (`logs/nx2saria.log` no Linux). A linha *Game Folder* do launcher abre essa pasta. Cada início do jogo renomeia os logs anteriores: o log da última execução vira `nx2saria.1.log`, e assim por diante até `nx2saria.4.log`. Depois de um crash, anexe o `nx2saria.log` antes de iniciar o jogo de novo, ou o `nx2saria.1.log` depois.
- **O log do launcher** é `data\logs\launcher.log` na pasta do launcher: `%LOCALAPPDATA%\Programs\NX2Saria` no Windows, `~/.local/share/nx2saria` no Linux. *Settings > Open Logs Folder* no launcher abre essa pasta. É ele que se anexa num problema de instalação, atualização ou compilação.
- As linhas abaixo estão como o jogo as escreve; `...` representa as partes que mudam. A maioria das linhas começa com `[host] `: procure o texto que vem depois.
- O log escreve as pastas da sua conta e o nome do seu computador de forma abreviada ([privacidade do log](../log-privacy.md), em inglês). Mesmo assim, leia o log antes de anexá-lo, e nunca anexe arquivos do jogo nem chaves.

As configurações citadas aqui são linhas do `nx2saria.ini` na pasta do jogo. O menu de configurações (F1, ou Minus e Plus juntos num controle) escreve esse arquivo; se ele ainda não existir, um arquivo de texto novo com esse nome funciona. Uma linha vale a partir do próximo início, ou na hora com Ctrl+F5 para as configurações que o menu não marca como *após reiniciar* ([Controles](controls.md#recarregar-o-nx2sariaini)).

## O jogo fecha ao iniciar ou na cena de abertura

Quando o jogo termina sozinho, a tela inicial do launcher diz isso, com um código:

- `The game ended with a fatal error (code 70): ...` ou outro código, com o texto da linha `FATAL:` perto do fim do log. O código 70 é um erro do qual o jogo não conseguiu seguir; a linha FATAL diz qual, muitas vezes memória que acabou.
- Código 71: o jogo travou (crash). O log termina com um relatório de crash que começa com `FATAL: ... at host ...`.
- Código 72: o dispositivo gráfico foi perdido: a GPU ou o driver parou. O log tem `FATAL: vk: the GPU device was lost (seen at: ...)`, e as linhas `vk:` antes dela dizem o que a GPU estava fazendo.

O que conferir:

1. **Memória no Windows.** Quando o Windows ficou sem a memória que pode prometer, o launcher diz `Windows ran out of memory it can promise (RAM plus page file), ...` e o log tem linhas `vk: system commit low: ...` antes do fim. Feche os programas que usam muita memória e configure o arquivo de paginação como as [orientações sobre memória](../README-BuildKit.md#playing) (em inglês) dizem: com 16 GB de RAM, um arquivo de paginação fixo de 32768 MB. Antes de chegar a isso, o jogo mostra *A memória do sistema está quase cheia, e o jogo pode parar com um erro de falta de memória.* quando a memória ficou quase esgotada por 20 segundos, e o log tem linhas `ram_warn:` com os números (`ram_warning = 0` desliga o aviso).
2. **O dispositivo gráfico foi perdido (código 72).** Atualize o driver de vídeo primeiro. No Linux, leia os itens sobre Radeon em [Problemas conhecidos](known-issues.md#gráficos): nas placas RX 400 e RX 500, *Limite de quadros* em 30 torna a queda mais rara. Nas RX 6000 com RADV o jogo já toma o mesh fallback sozinho. `mesh_fallback = 1` faz o jogo desenhar os seus programas de mesh como passes de computação, como ele já faz sozinho nas placas Intel, nas RX 6000 com RADV e nas versões do Mesa de Problemas conhecidos; o log passa a ter uma linha `vk: mesh fallback:`. Vale dizer na sua issue se isso ajuda.
3. **Um programa que não faz parte do jogo.** Quando o relatório de crash nomeia um arquivo de outro programa, o log diz `... is not part of the game: a recording, overlay or capture program put it into the game. Close that program or turn off its Vulkan capture, then start the game again`. Para as camadas Vulkan do Bandicam e do Mirillis Action!, o log diz o nome do programa e acrescenta que `vk_layers_off = recording` no `nx2saria.ini` as mantém fora do jogo, com o programa ainda aberto; a linha `vk: implicit layers` do log lista todas as camadas que outros programas põem no jogo. Quando o crash acontece na thread que conversa com o RivaTuner Statistics Server, o relatório diz isso, e `rtss = 0` impede o jogo de chamá-lo.
4. **O dump errado.** A compilação para com `this is not game version 1.1.1: ...` quando o dump é de outra atualização: instale a atualização 1.1.1 no console e faça o dump do jogo de novo.

Abra uma issue quando nada disso se aplicar, com o `logs/nx2saria.log` da execução que terminou. Para o código 72 no Linux, junte as linhas do kernel depois da queda (`journalctl -k -b`). Depois de um crash, o launcher também pode enviar o log por você: ele pergunta *Send the log of this crash?* ([relatórios de sessão](telemetry.md)).

## Tela preta ou sem imagem

- **Depois de mudar configurações de tela no menu.** Uma mudança em *Tela cheia*, *Resolução*, *VSync* ou *Saída HDR* abre *Manter estas configurações de tela?* depois de Apply; sem resposta, ela volta atrás sozinha depois de 15 segundos. F11 liga e desliga a tela cheia sem bordas a qualquer momento.
- **No monitor errado.** `monitor` escolhe em qual a janela abre: `auto` (o padrão), `primary`, um número ou parte do nome do monitor. Num terminal aberto na pasta do jogo, `.\ocarina.exe --list-monitors` (PowerShell) ou `./ocarina --list-monitors` (Linux) lista os monitores. Com `monitor` definido, o log diz qual ele escolhe numa linha `gfx: NX2SARIA_MONITOR=... picks monitor ...`.
- **Na placa de vídeo errada.** O log nomeia a GPU que o jogo usa numa linha `vk: using gpu ...`. Por padrão ele pega primeiro uma placa dedicada; *Placa de vídeo* no menu de configurações, ou `gpu_name` (parte do nome da placa), escolhe outra.
- **HDR.** Quando a tela não oferece nenhum formato HDR, a imagem fica em SDR e o log diz `hdr: the display offers no HDR10 format, so the picture stays SDR (...)`. No Windows, ligue antes *Usar HDR* nas configurações de vídeo.
- **Começar com as configurações padrão.** Renomeie o `nx2saria.ini` (para `nx2saria.ini.old`, por exemplo; não para `nx2navi.ini`, que o jogo renomeia de volta) e inicie o jogo: o log diz `cfg: no settings file at ...` e toda configuração volta ao padrão. Se isso ajudar, devolva as suas linhas antigas aos poucos para achar a que causa o problema.
- **Uma pausa, não uma tela preta.** O primeiro início depois de uma instalação, de uma atualização ou de uma atualização de driver pode pausar enquanto shaders e pipelines são compilados ([abaixo](#pausas-ao-entrar-numa-área-ou-depois-de-uma-atualização)).

Se a imagem continuar preta com as configurações padrão, abra uma issue com o log. O README diz que algumas GPUs AMD integradas falham na tela de título; o log de um PC assim ajuda.

## Taxa de quadros baixa

1. **Veja para onde vai o tempo.** F10 (L3 e R3 juntos num controle) mostra a taxa de quadros e depois um painel completo com a carga da GPU e do processador, *Preparo de quadro da GPU*, *Esperas de pipeline* e *Esperas de shader*. A cada minuto o log escreve `frametime: ...: ... frames in ... s, mean ... fps, 1% low ... fps, over 25 ms ..., 50 ms ..., 100 ms ...`, com as causas dos quadros lentos na linha seguinte, e o mesmo para a execução inteira no fim (`frametime: exit: ...`).
2. **O preset de qualidade.** O log diz qual preset o jogo escolheu para o seu PC e por quê: `preset: recommended ...: ...` e `preset: in use ... (...)`. *Configurações > Tela > Imagem > Preset de qualidade* escolhe *Baixo* ou *Médio*; *Resolução da cena* e *Resolução dinâmica* reduzem o tamanho da cena 3D, e *Resolução* o da imagem ([Controles](controls.md#presets-de-qualidade), [Presets de qualidade](../presets.md), em inglês).
3. **A placa de vídeo.** Um notebook com duas GPUs precisa usar a dedicada: confira a linha `vk: using gpu ...` e escolha a placa em *Placa de vídeo* se for a integrada.
4. **Memória de vídeo.** Quando ela acaba, o jogo mostra *A memória de vídeo acabou, e por isso o jogo está lento.* com o que reduzir, e o log tem linhas `vram_warn: notice ...` e `mem_budget: video memory critical, ...`.
5. **O limite de quadros.** `fps_limit` é 60 por padrão. O preset *Baixo* põe 30 numa GPU integrada e 40 num portátil, e o perfil do Steam Deck põe 40; *Limite de quadros* no menu muda isso. Um limite mais baixo que o PC sustenta é mais suave que um mais alto que ele não alcança.
6. **No Linux.** Um kernel anterior ao 6.7 deixa o jogo muito mais lento: o log diz `mem: write watch off: ...` em vez de `mem: write watch on: ...`. No Mesa 26.2 e 26.3, as placas Radeon com mesh shaders (RX 6000 e mais novas) desenham parte da cena pelo mesh fallback, o que custa um pouco de taxa de quadros (a linha `vk: mesh path:`; [Problemas conhecidos](known-issues.md#gráficos)).

A taxa de quadros que cai só nos menus de pausa em alguns PCs com Windows é acompanhada na [issue #38](https://github.com/Larbaco/NX2Saria/issues/38): junte o seu log lá em vez de abrir uma issue nova.

## Pausas ao entrar numa área ou depois de uma atualização

- **Shaders e pipelines.** A primeira visita a uma área, e o primeiro início depois de uma instalação, de uma atualização ou de uma atualização de driver, podem pausar enquanto shaders e pipelines são compilados; os inícios seguintes os leem dos caches. O log nomeia as esperas longas em linhas `vk_pipeline: a pipeline a draw missed was usable after ... ms: ...`, e as linhas `frametime:` contam os quadros lentos por causa (`pipeline`, `translation`, `texture` e outras).
- **Depois de uma atualização**, o launcher compila antes os shaders que conhece (*Prepare the Shaders*, com `Built ... of ... shaders for your graphics card`), para que o jogo pare menos por causa deles.
- **Na NVIDIA**, quando os shaders são compilados de novo a cada início, o cache de shaders do driver está cheio: [Problemas conhecidos](known-issues.md#shaders-e-pipelines) diz o que ajustar.
- **Um mapa das pausas.** `stutter_map = 1` faz o jogo contar as pausas por área e escrever o resumo no log a cada cinco minutos de jogo e no fim (`stutter map (exit): ...`). Anexe esse log a uma issue sobre pausas.
- **O Campo de Hyrule com 16 GB de RAM** pode ficar sem memória: veja as [orientações sobre memória](../README-BuildKit.md#playing) (em inglês).

## Sem som

- **Confira as linhas `audio:` do log no início.** `audio: SDL device '...' opened, ...` diz que o som tem um dispositivo. `audio: no output device (...): mixing without sound` ou `audio: SDL audio init failed (...): mixing without sound` diz que não tem: o jogo continua, em silêncio.
- **O dispositivo.** O jogo toca no dispositivo de reprodução padrão do sistema e o acompanha quando ele muda. `audio_device` nomeia outro: um número ou parte do nome. Num terminal aberto na pasta do jogo, `.\ocarina.exe --list-audio-devices` (PowerShell) ou `./ocarina --list-audio-devices` (Linux) lista os dispositivos. Quando o nomeado não é encontrado, o log lista os dispositivos e o jogo toca no padrão ([Controles](controls.md#saída-de-áudio)).
- **O volume.** *Volume* no menu de configurações (`volume`, 100 por padrão).
- **Só com a janela em segundo plano.** `background_mute = 1` silencia o jogo enquanto a janela dele não tem o foco; o padrão é 0. A linha `input: cursor_hide = ..., background_mute = ...` do log diz qual vale.
- **Sem som de propósito.** A variável de ambiente `NX2SARIA_AUDIO=none` desliga o som (`audio: NX2SARIA_AUDIO=none: mixing without a device`).

## O controle não responde

- **Ele foi encontrado?** O log diz `input: no gamepad (keyboard only until one is connected)` quando nenhum foi, e `input: gamepad "..." in use (...)` para o que o jogo lê. Um controle ligado durante o jogo é encontrado em até um segundo, e o jogo lê o último que foi apertado.
- **Encontrado, mas não como controle.** `input: joystick "..." (...) has no gamepad mapping in SDL: not used (...)` quer dizer que o controle precisa de um mapeamento do SDL, que a variável de ambiente `SDL_GAMECONTROLLERCONFIG` pode dar.
- **ZL e ZR.** Os gatilhos contam depois que o controle os informou em repouso por um segundo inteiro. Um controle que informa um gatilho apertado desde o início o mantém desligado; o log diz `input: gamepad "...": the ... trigger has read held for 10 s ...`.
- **O menu de configurações está aberto.** Enquanto ele está aberto, o jogo não recebe nenhuma entrada. F1, ou Minus e Plus juntos, fecha o menu.
- **Os botões errados.** *Layout dos botões* na aba Controles decide qual botão frontal é o A do jogo: *Nintendo (A à direita)* pela posição, *Xbox (A embaixo)* ou *PlayStation (A embaixo)* pelo rótulo. *Restaurar todos os botões* desfaz o remapeamento.
- **Controles específicos.** O Switch 2 Pro Controller no Windows precisa de um programa de ponte, e um DualShock 3 no Windows precisa de `ds3 = 1`: [Controles](controls.md#controles-do-nintendo-switch-2) traz os dois.
- **Mira por giroscópio.** O log diz `input: motion sensors on "..."` para um controle cujo giroscópio o jogo lê, ou `input: "..." has no gyro and accelerometer: ...`. *Controles de movimento* liga e desliga ([Controles](controls.md#giroscópio)).
- **Teclado e mouse** só contam enquanto a janela do jogo está na frente.

## A atualização ou a compilação parou

- **A tela do launcher** diz *The Update Stopped* (durante o download ou a verificação do download) ou *The Build Stopped*, com o erro, e *Nothing in your game folder was changed.* quando for o caso. Escolha *Try Again* primeiro. Se parar de novo, *Copy Report* copia o que aconteceu: cole numa issue junto com o `launcher.log`.
- **A verificação de atualização falhou** (*Could not check*). O limite de requisições do GitHub responde `GitHub refused the request (rate limit); try again ...`; escolha a linha de novo mais tarde.
- **Um download que não confere.** O launcher confere o tamanho e o SHA-256 de cada arquivo que baixa, e descarta o arquivo que não confere (`...: sha256 ..., expected ...`). *Try Again* baixa de novo.
- **Um erro de certificado.** A mensagem do launcher termina com `Security software that scans encrypted connections (HTTPS or SSL scanning) or a proxy may be replacing the certificate: ...`, ou fala do relógio do PC quando ele está errado.
- **Espaço em disco.** O jogo precisa de cerca de 34 GB no disco dele, e o launcher diz quanto falta (`there is no room for ...`, `... has ... GB free and this build needs ... GB there: ...`).
- **As ferramentas de compilação não iniciam.** No Windows, `... the build tools are damaged, or security software blocks them` quer dizer que o compilador não conseguiu rodar: veja [Antivírus](#o-antivírus-removeu-ou-bloqueou-o-jogo).
- **No Linux, pacotes faltando.** A compilação para com `Missing Linux build tools or headers: ...` e o comando que os instala na sua distribuição. O NX2Saria não instala pacotes do sistema por conta própria.
- **O jogo está aberto.** `Close the game first: the update rebuilds it.`
- **Uma versão nova que não inicia.** O launcher volta para a versão anterior e diz `Version ... did not start, so NX2Saria went back to ...`; ele não instala essa versão de novo sozinho. Anexe o `launcher.log` e o `data\logs\crash.log` a uma issue.
- **O launcher foi fechado durante uma compilação.** Ele diz qual tarefa não terminou; Play inicia a última compilação concluída e *Rebuild the Game* termina o resto.

## O antivírus removeu ou bloqueou o jogo

No Windows, o launcher compila o jogo no seu PC. Alguns programas de segurança tratam esse programa novo, ou as ferramentas de compilação que o criam, como suspeitos.

**O que o launcher baixa:**

- as atualizações do launcher e do runtime Python dele, das versões deste projeto no GitHub, cada uma conferida pelo tamanho e pelo SHA-256 do manifesto de atualização da versão;
- as ferramentas de compilação (o compilador e as bibliotecas dele, cerca de 170 MB) do servidor de pacotes do MSYS2 (`repo.msys2.org`, ou `mirror.msys2.org`), cada pacote conferido pelo SHA-256 que a versão lista em `toolchain.lock.json`, e um pacote Python (`zbic`) do PyPI, conferido pelo SHA-256 que o PyPI informa para ele.

**O que ele compila no seu PC:** o `ocarina.exe` na pasta do jogo, a partir do seu próprio dump. Ninguém mais tem o mesmo arquivo: ele é novo, não é assinado e não tem uma reputação que um antivírus possa consultar, e é por isso que alguns antivírus o retêm ou o removem. Um antivírus que bloqueia o compilador faz a compilação parar com `... the build tools are damaged, or security software blocks them`.

**Confira o que você baixou.** Toda versão tem um `SHA256SUMS.txt` e um atestado de procedência assinado pelo GitHub: [Verificar o download](install.md#verificar-o-download) mostra como conferir o instalador ou a AppImage. O `ocarina.exe` é compilado no seu PC, então ele não está em nenhuma lista: o que pode ser conferido são os arquivos a partir dos quais ele foi compilado.

**Adicione uma exceção** só para arquivos que você conferiu. Na Segurança do Windows: *Proteção contra vírus e ameaças*, *Gerenciar configurações* em *Configurações de proteção contra vírus e ameaças*, *Adicionar ou remover exclusões*, *Adicionar uma exclusão*, *Pasta*. Adicione:

- a pasta do launcher, `%LOCALAPPDATA%\Programs\NX2Saria` (as ferramentas de compilação ficam na pasta `toolchain` dela; quando esse caminho tem caracteres fora da página de código do seu sistema, elas ficam em `C:\NX2Saria\toolchain`);
- a pasta do jogo, que a linha *Game Folder* do launcher mostra.

Outros programas de segurança têm o seu próprio jeito de adicionar uma pasta: veja a documentação deles.

**Quando arquivos foram removidos,** restaure-os da quarentena do antivírus (na Segurança do Windows, *Histórico de proteção*) depois de adicionar as exceções, e então inicie o jogo pelo launcher. Quando só o executável do jogo sumiu e não pode ser restaurado, o launcher abre na primeira tela: *Begin Installation* compila o jogo de novo a partir dos arquivos da última compilação (antes pede o seu dump, quando *Game Dump* não indica nenhum), e o `launcher.log` diz `compile: the game's executable is missing (ocarina.exe), so it is compiled again`. Se o jogo ainda não iniciar, abra uma issue com o `launcher.log`.

## Abrir uma issue

Abra uma issue em https://github.com/Larbaco/NX2Saria/issues. Diga qual versão, sistema operacional, GPU e driver você usa e como fazer o problema acontecer, e anexe:

- o `logs/nx2saria.log` de uma execução que mostra o problema (`nx2saria.1.log` depois que o jogo foi iniciado de novo);
- o `launcher.log` para um problema de instalação, atualização ou compilação;
- para uma imagem errada, uma captura de bug: F8 no jogo salva o lugar, a imagem e as configurações ([capturas de bug](../bug-capture.md), em inglês).

Nunca anexe arquivos do jogo nem chaves.
