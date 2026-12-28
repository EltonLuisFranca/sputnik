-- Atalhos do Sputnik para o Hyprland (0.55 ou mais novo, configuração em Lua).
-- Inclua no fim do seu hyprland.lua (o instalador mostra a linha pronta). Para trocar uma tecla, copie
-- este arquivo para a sua pasta e inclua a cópia: este é substituído a cada instalação.

local sputnik = os.getenv("HOME") .. "/.local/bin/sputnik "

-- SUPER + A: abre o campo de texto
hl.bind("SUPER + A", hl.dsp.exec_cmd(sputnik .. "texto"), { description = "Sputnik: escrever" })

-- SUPER + S segurado: fala enquanto segura
hl.bind("SUPER + S", hl.dsp.exec_cmd(sputnik .. "falar ligar"), { description = "Sputnik: falar segurando" })
hl.bind("SUPER + S", hl.dsp.exec_cmd(sputnik .. "falar desligar"), { release = true, description = "Sputnik: parar de falar" })

-- SUPER + ESC: para tudo. Vale também com a tela bloqueada.
hl.bind("SUPER + escape", hl.dsp.exec_cmd(sputnik .. "parar"), { locked = true, description = "Sputnik: parar tudo" })
