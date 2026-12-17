<!-- translation: lang=pt-BR source=docs/known-issues.md source-hash=66ec3f1b95bee96f7e86186954092d3708e8ff14 reviewed=no -->
<!-- languages -->
[English](../known-issues.md) · **Português (Brasil)** · [Русский](../ru/known-issues.md) · [简体中文](../zh-Hans/known-issues.md)

> Tradução da [versão em inglês](../known-issues.md). Se as duas divergirem, vale a versão em inglês.
>
> Esta tradução ainda não foi revisada por um falante nativo. Correções são bem-vindas no [rastreador de issues](https://github.com/Larbaco/NX2Saria/issues).
<!-- /languages -->
# Problemas conhecidos

Problemas que conhecemos na versão atual e o que os evita. Quando um deles é corrigido, ele sai desta lista e as notas de versão dizem isso. O [README](../../README.pt-BR.md#status-e-problemas-conhecidos) traz o estado geral do projeto, e [Solução de problemas](troubleshooting.md) parte do que você vê quando outra coisa dá errado.

## Kernel do Linux

- **No Linux, um kernel anterior ao 6.7 deixa o jogo muito mais lento.** O jogo acompanha a memória que escreveu pela
  proteção de escrita assíncrona do userfaultfd do kernel, que chegou no Linux 6.7. Sem ela, o jogo roda a cerca de
  1 fps onde copia a sua memória para a GPU; onde compartilha essa memória pelo udmabuf ([guia do
  launcher](../launcher.md#linux-guest-memory), em inglês) ele ainda roda, mas mais lento e com travadas longas. Um
  kernel mais novo compilado sem userfaultfd, ou um sandbox que o bloqueia, dá no mesmo. O
  launcher avisa na tela inicial (*Linux Kernel*), o jogo mostra um aviso por alguns segundos ao começar, e o log do
  jogo nomeia o kernel numa linha `mem: write watch off: ...` (`mem: write watch on` quando funciona). Atualize o sistema para o Linux 6.7 ou posterior;
  o SteamOS 3.8 já tem.

## Gráficos

- **O AMD FSR 3.1 e o FSR 4 podem mostrar falhas visuais no Windows**: manchas pretas ou escuras e cintilação enquanto a câmera ou o Link se movem, quando a cena é renderizada menor que a imagem, e rastros atrás de personagens em movimento. O upscaling bilinear, ou a cena no tamanho da janela sem upscaler, evita as manchas. Relatado ao projeto original como tangerineturtle1/NX2navi#794, tangerineturtle1/NX2navi#475 e tangerineturtle1/NX2navi#736.
- **FSR 4 em Radeon RX 6000 (RDNA 2)**: o driver da AMD oferece o FSR 4 nessas placas e ele funciona, mas custa muito mais tempo de GPU do que nas placas mais novas (cerca de 12 ms por quadro em 1440p em uma RX 6750 XT). O FSR 3.1 é a opção mais leve nelas.
- **No Linux com Mesa 26.2.0 a 26.2.7 ou com Mesa 26.3, as placas Radeon com mesh shaders (RX 6000 e mais novas) desenham parte da cena pelo mesh fallback.** Os task shaders dessas versões do Mesa têm uma falha que terminava o jogo com "the GPU device was lost" segundos depois do início da sessão (visto numa RX 6800S). O jogo passa a usar o mesh fallback ali sozinho: a grama e outros objetos desse tipo custam um pouco de taxa de quadros e aparecem um instante depois na primeira vez em que são vistos numa partida. A linha `vk: mesh path:` do log diz quando isso acontece. O Mesa 26.2.8 tem a correção, e o jogo volta a desenhar nativamente nele; nenhuma versão 26.3 a tem ainda. `mesh_fallback = 0` no `nx2saria.ini` desenha nativamente em qualquer Mesa.
- **No Linux com RADV em Radeon RX 6000 (RDNA 2), o jogo desenha os programas de mesh pelo mesh fallback.** Draws de mesh nativos perderam a GPU em jogo (o kernel reinicia a placa e a sessão do desktop pode cair). Visto numa RX 6700 com Mesa 25.2.8 no Campo de Hyrule. O jogo toma o fallback sozinho nas NAVI21–NAVI24 discretas; as linhas `vk: mesh path:` e `vk: mesh fallback:` do log dizem quando isso acontece. `mesh_fallback = 0` desenha nativamente de novo.
- **No Linux, o jogo pode terminar com "the GPU device was lost" nas placas Radeon RX 400 e RX 500.** Os relatórios de sessão mostram isso em RX 480 e RX 580 com Mesa 26.2 e 26.3, segundos ou minutos depois do início da sessão, e com muito mais frequência a 45 quadros por segundo ou mais do que a 30. A causa ainda não é conhecida. *Limite de quadros* em 30 torna a queda mais rara. Se acontecer com você, abra uma issue com o `logs/nx2saria.log` e as linhas do kernel depois da queda (`journalctl -k -b`).
- **No Linux, portáteis com GPU AMD Ryzen Z1 (Phoenix) e uns 14 GB ou menos de RAM visíveis ao sistema podem terminar com "the GPU device was lost"**, quase sempre na Floresta Kokiri. A memória do sistema que a GPU pode mapear (o GTT, cerca de metade da RAM que o sistema vê) enche, o kernel recusa o próximo trabalho da GPU e o driver informa o dispositivo como perdido: o log traz `radv/amdgpu: Not enough memory for command submission` logo antes. Sessões na mesma GPU com uns 15 GB visíveis não o perderam. O jogo agora mantém a maior parte da própria memória mapeada abaixo desse limite (a linha `mem: UMA GTT: on` do log), o que deve tornar isso mais raro; ainda não está confirmado que baste, e continuamos trabalhando nisso. Se acontecer com você, abra uma issue com o `logs/nx2saria.log`.

## Geração de quadros

- **No Linux, ela é só 2x e SDR.** Com o HDR ligado, a linha do menu diz que ela está desligada, e por quê.
- **Giros rápidos da câmera perto de uma parede ficam borrados nas bordas** dos quadros gerados, e o brilho da Navi também. Isso é comum na geração de quadros quando o jogo renderiza por volta de 40 fps. Uma taxa de quadros renderizada mais alta diminui o efeito.

## Shaders e pipelines

- **A primeira inicialização depois de uma instalação, de uma atualização ou de uma atualização de driver, e a primeira visita a uma área, podem ter pausas** enquanto shaders e pipelines são compilados. As inicializações seguintes os leem dos caches.
- **No NVIDIA, uma atualização ou a primeira inicialização volta a compilar os shaders** (a atualização fica muitos minutos em "Built ... shaders for your graphics card", ou toda inicialização tem pausas como depois de uma instalação) quando o cache de shaders do driver está cheio: o driver descarta shaders antigos para abrir espaço, e o jogo os compila de novo. No Painel de Controle da NVIDIA, em Gerenciar as configurações 3D, defina **Tamanho do cache do sombreador** como 10 GB ou Ilimitado.
- **Um jogo encerrado à força**, em vez de fechado, pode deixar o cache de pipelines sem ser gravado depois que o cache foi renovado. Nesse caso, a execução seguinte o grava.

## Trackers de mapa

- **Na tela de título, o Ocarina Atlas procura o Link na memória do jogo** até que um save seja carregado. A API de tracker limita isso a cerca de dois segundos de leitura por minuto, e o log avisa uma vez quando o limite é atingido.

## Relatar um problema

Abra uma issue em https://github.com/Larbaco/NX2Saria/issues e anexe `logs\nx2saria.log` (`logs/nx2saria.log` no Linux) da pasta do jogo. [Solução de problemas](troubleshooting.md#abrir-uma-issue) diz o que mais ajuda.
