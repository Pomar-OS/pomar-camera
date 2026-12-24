🇧🇷 Português · [🇺🇸 English](README.en.md)

# Pomar Espelho

Fotos e vídeos com a câmera, com contagem regressiva, flash na tela e 16 efeitos ao vivo.

Faz parte do **[Pomar OS](https://github.com/Pomar-OS/pomar-os)**, que dá o jeito do Mac a qualquer computador com Ubuntu 24.04, principalmente aos Macs antigos. O desenvolvimento acontece no `pomar-os`; este repositório é uma cópia sincronizada a cada versão, para quem quer estudar ou reaproveitar só este programa.

## O que faz

- Três modos: quatro fotos seguidas (grade 2×2), foto única e vídeo com som (MP4)
- Efeitos ao vivo: Sépia, Preto e Branco, Lápis de Cor, Termal, Raio X, Pop Art, Quadrinhos, Bolha, Redemoinho, Túnel de Luz, Olho de Peixe e outros
- As fotos ficam em Imagens ▸ Espelho; Delete manda para a Lixeira
- Sem câmera, o app avisa e desliga o botão

## Atalhos

| Atalho | O que faz |
|---|---|
| ⌘T | tirar foto |
| ⌘E | efeitos |
| ⌘← / ⌘→ | trocar de efeito |

## Usar

O jeito mais simples é instalar o Pomar OS inteiro: veja o [guia de instalação](https://github.com/Pomar-OS/pomar-os/blob/main/docs/INSTALAR.md).

Para estudar ou rodar só este programa num Ubuntu 24.04 com KDE Plasma 5, o código está em `src/` (com `src/comum/`, a biblioteca comum dos apps). As dependências de cada app estão na etapa `75-macos.sh` do pomar-os.

Os nomes que aparecem na tela vêm do pacote de marca (`src/comum/marca.py`).

## Testes

Os arquivos `teste_*.py` rodam sem tela (`QT_QPA_PLATFORM=offscreen`), com dados e serviços falsos.

## Licença e autores

GPL-3.0. Criado por **Alan Grossi** e **Claude** (Anthropic), 2026.

