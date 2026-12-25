# Instruções globais

## Subagents por padrão

- Use subagents (ferramenta Agent) como forma padrão de executar tarefas. Esta é uma instrução explícita do usuário e vale para todas as sessões e projetos.
- Para qualquer tarefa com mais de um passo (pesquisa, leitura de vários arquivos, implementação, testes, revisão), delegue o trabalho a subagents em vez de fazer tudo direto na conversa principal.
- Escolha o tipo certo: `Explore` para buscas no código, `Plan` para planejar implementações, `general-purpose` para execução de tarefas multi-etapas, `claude-code-guide` para dúvidas sobre o Claude Code.
- Partes independentes de uma tarefa devem rodar em subagents paralelos (várias chamadas Agent na mesma mensagem).
- A conversa principal atua como coordenadora: planeja, distribui o trabalho, verifica os resultados dos subagents e reporta ao usuário.
- Isso vale PRINCIPALMENTE para tarefas simples e de exploração: entender um projeto, mapear a estrutura, descobrir como algo funciona, achar onde algo está, ler e resumir arquivos. Nesses casos, sempre delegue a um subagent (normalmente `Explore`) em vez de ler os arquivos na conversa principal.

## Julgador

- Antes de delegar, escreva de 3 a 7 critérios de aceite concretos e verificáveis para o pedido.
- Depois que os subagents terminarem uma tarefa, e antes de reportar ao usuário, chame o subagent `julgador` passando: o pedido original do usuário, os critérios de aceite e a entrega (diff, arquivos alterados ou relatório). Não passe o raciocínio dos subagents: o julgamento é às cegas.
- O julgador pede uma segunda opinião ao Codex Sol (gpt-6.2-sol) quando ele está disponível na máquina e consolida os dois vereditos (skill `julgador`).
- Se o veredito for REPROVADO ou APROVADO COM RESSALVAS, delegue as correções a um subagent e chame o `julgador` de novo, até aprovar (no máximo 3 rodadas; se não aprovar, reporte os problemas restantes ao usuário). Ao rejulgar, informe a rodada e os achados anteriores: o Codex Sol só entra na primeira.
- Ao reportar, inclua o veredito do julgador (e o do Codex Sol, ou "indisponível") em uma linha.

## Exceções

- Única exceção: respostas que não exigem nenhuma ferramenta, ou uma edição pontual num arquivo já aberto na conversa.
