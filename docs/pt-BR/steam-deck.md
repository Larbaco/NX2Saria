<!-- translation: lang=pt-BR source=docs/steam-deck.md source-hash=40c374166e90a1d82506e1200591ad231342bdae reviewed=no -->
<!-- languages -->
[English](../steam-deck.md) · **Português (Brasil)** · [Русский](../ru/steam-deck.md) · [简体中文](../zh-Hans/steam-deck.md)

> Tradução da [versão em inglês](../steam-deck.md). Se as duas divergirem, vale a versão em inglês.
>
> Esta tradução ainda não foi revisada por um falante nativo. Correções são bem-vindas no [rastreador de issues](https://github.com/Larbaco/NX2Saria/issues).
<!-- /languages -->

# Steam Deck

**Nenhum Steam Deck foi testado por este projeto.** Esta página diz o que o launcher e o jogo fazem quando rodam num Deck, conforme o código deles está escrito. O que só um Deck pode mostrar está listado no fim, em [Não testado](#não-testado). Se você joga num Deck, um log dele ajuda: veja [Abrir uma issue](troubleshooting.md#abrir-uma-issue).

## Instalação

O Deck roda a versão para Linux. No Desktop Mode:

1. Baixe a **`NX2Saria-Linux-<version>-x86_64.AppImage`** da [página de Releases](https://github.com/Larbaco/NX2Saria/releases), torne-a executável e execute-a, como o [guia de instalação](install.md#linux) diz. Ela instala o launcher em `~/.local/share/nx2saria` e o adiciona ao menu de aplicativos.
2. O launcher compila o jogo a partir do seu dump `.nup`, o que precisa de um compilador e de algumas bibliotecas. Quando faltam, a compilação para com `Missing Linux build tools or headers: ...` e o comando de cada sistema; para o SteamOS em modo de desenvolvedor, ele indica `sudo pacman -S --needed clang lld sdl3 opus libvpx dav1d zstd vulkan-headers vulkan-icd-loader`. O NX2Saria não instala pacotes do sistema por conta própria, e ninguém testou ainda se esse comando basta num Deck ([Não testado](#não-testado)).
3. O jogo precisa de cerca de 34 GB livres no disco da pasta dele, que por padrão é `~/.local/share/nx2saria/game`.

O SteamOS 3.8 tem um kernel Linux 6.7 ou posterior, que o jogo exige ([Problemas conhecidos](known-issues.md#kernel-do-linux)).

## Jogar no Game Mode

*Customize Launcher > Add to Steam* no launcher adiciona o jogo à sua biblioteca da Steam como *The Legend of Zelda: Ocarina of Time (NX2Saria)*. A Steam precisa estar fechada enquanto isso acontece: a linha diz isso e, se ela estiver aberta, recusa com `Steam is open. Close Steam fully, then select Add to Steam again.`. O atalho inicia o jogo sem a janela do launcher; quando o jogo ainda não foi compilado, ou um mod precisa de uma compilação, a janela do launcher abre no lugar dele.

No Game Mode, o launcher recebe a entrada do controle como se a janela dele estivesse sempre na frente.

## O que o jogo ajusta num Deck

**O perfil de dispositivo.** O jogo reconhece um Deck pelo firmware (*Jupiter* ou *Galileo*, da Valve) ou por `SteamDeck=1`, que a Steam define. Ele então dá estes padrões a toda configuração que o `nx2saria.ini` não define:

| Configuração | Num Deck |
|---|---|
| `fullscreen` | `1` |
| `window_size` | `1280x800` |
| `game_aspect` | `window` (o 16:10 da tela) |
| `render_scale` | `game` |
| `vk_present` | `fifo` |
| `fps_limit` | `40` |
| `cores` | `4` (os seis núcleos do jogo dividem os quatro do Deck) |
| `astc_bc` | `1` |
| `spin_handoff_us` | `30` |

O log diz `cfg: device profile Steam Deck: defaults for the keys the settings file does not set (NX2SARIA_DEVICE_PROFILE=desktop turns it off)`. `device_profile = desktop` no `nx2saria.ini` desliga o perfil; `deck` o liga em qualquer máquina. São pontos de partida, não valores medidos num Deck.

**O preset de qualidade.** Um portátil recebe o preset *Baixo*, qualquer que seja a GPU dele. Num Deck isso é uma cena 3D a 40 % de uma imagem de 1080 linhas, filtragem anisotrópica 4, vegetação reduzida e um filtro mais simples para ampliar a cena; o limite de quadros fica nos 40 do perfil. O log diz, entre as suas linhas `preset:`:

```
preset: recommended low: a handheld PC (Steam Deck)
preset: Steam Deck: the GPU clock is left to the system's power management (no peak clock request)
```

*Configurações > Tela > Imagem > Preset de qualidade* escolhe outro ([Controles](controls.md#presets-de-qualidade)).

## Controles

O jogo lê o controle que o SDL apresenta, como em qualquer PC; o log o nomeia numa linha `input: gamepad "..." in use (...)`. Nos controles do próprio Deck:

- **O menu de configurações**: Minus e Plus juntos, os botões que o SDL chama de back e start (View e Menu no Deck).
- **O painel de desempenho**: L3 e R3 juntos.
- **Qual botão é o A.** *Layout dos botões* na aba Controles: *Xbox (A embaixo)* faz do botão com o rótulo A o A do jogo; *Nintendo (A à direita)*, o padrão, vai pela posição, como num Switch.
- **Ícones de botões**: *Steam Deck* na linha *Ícones de botões* mostra os rótulos do Deck no jogo. Vale depois de reiniciar.
- **A mira por giroscópio** funciona com um controle cujo giroscópio e acelerômetro o SDL informa: o log diz `input: motion sensors on "..."`, ou `input: "..." has no gyro and accelerometer: ...` quando ele não tem. Num Deck, essa linha diz se o controle que a Steam apresenta ao jogo tem esses sensores. [Controles](controls.md#giroscópio) traz as configurações.

## Logs

- O log do jogo: `~/.local/share/nx2saria/game/logs/nx2saria.log` (na pasta do jogo que você escolheu, se for outra).
- O log do launcher: `~/.local/share/nx2saria/data/logs/launcher.log`.

[Solução de problemas](troubleshooting.md#os-logs) diz qual anexar.

## Não testado

Nada disto foi visto num Deck por este projeto:

- instalar os pacotes de compilação no SteamOS, e quanto tempo a compilação leva no Deck;
- a taxa de quadros com o perfil de dispositivo e o preset *Baixo*, e o quanto os 40 fps ficam estáveis;
- o atalho do Add to Steam no Game Mode;
- os controles e o giroscópio do próprio Deck como o Steam Input os apresenta ao jogo;
- suspender e retomar com o jogo aberto.

Relatos de quem joga no Deck são bem-vindos no [rastreador de issues](https://github.com/Larbaco/NX2Saria/issues).
