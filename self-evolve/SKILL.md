---
name: self-evolve
description: Planta antes da obra. Divide um trabalho grande em partes com endereço, motivo e checagem, aprova essa planta com o usuário, constrói e julga parte por parte no goal-loop e, no fim, propõe melhorias no método. Use antes de implementar algo com várias partes que se conferem em separado (cenário ou casa de jogo, tela ou fluxo novo, módulo ou migração com vários arquivos, curso ou documento longo), quando o usuário pedir planta, matriz, planejar cada parte antes ou gerenciar por partes, ou quando uma entrega grande voltou reprovada sem dizer onde. Não use em edição pontual, correção de um bug, pergunta, pesquisa ou trabalho de uma parte só.
---

# Self-evolve

Tudo o que vai ser feito existe primeiro como linha de uma **planta**: o que é, onde fica, por que existe e como se sabe que ficou pronto. Sem linha na planta, não se constrói. Isso dá três coisas: o loop avança uma parte por vez, o juiz aponta a parte exata que falhou, e só ela volta.

Esta skill faz a planta e encadeia o que já existe. O loop é do `goal-loop`, o julgamento é do `julgador` (em jogos, `curadoria`), e as regras do projeto moram no brain.

## Vale a pena aqui?

Faça planta quando houver **três ou mais partes que se conferem em separado**. Se couber numa edição, se for um bug com um teste que o prova ou se for pergunta ou pesquisa, saia desta skill e faça direto: a planta custaria mais que a obra.

Na dúvida, sugira em uma linha ("isto pede uma planta antes, posso montar?") e siga a resposta.

## 1. Desenhe a planta

Leia o que já existe (código, dados, roteiro, regras do brain) e escreva `docs/plantas/<nome>.json`. Formato, modelo para copiar e exemplos por tipo de trabalho: [references/planta.md](references/planta.md).

- **Endereço:** o lugar da parte. Numa casa, a célula da grade; numa tela, a região; em código, o arquivo; num texto, a seção.
- **Índice:** o que se repete (texturas, tokens de design, contratos, fontes) recebe um código numa tabela, e as partes apontam para o código. Trocar a textura muda uma linha e reabre só quem a usa.
- **Motivo:** uma frase. Parte sem motivo sai da planta.
- **Checagem:** um comando que falha hoje e passa quando a parte estiver certa. O que só uma pessoa julga leva `"aprovacao": "usuario"`, diz o que ela deve olhar e lista os arquivos do `resultado`: se um deles mudar depois, a aprovação vence.

Confira:

```bash
python <pasta-da-skill>/scripts/planta.py conferir docs/plantas/<nome>.json --linha-de-base
```

Ele acusa parte sem id, endereço, motivo ou checagem, código fora do índice, lugar esquecido e duas partes no mesmo espaço.

**Escreva as checagens agora**, antes de qualquer obra: teste escrito junto com a parte tende a aprovar o que saiu. A linha de base roda todas e diz quais já passam (parte pronta ou checagem fraca) e quais talvez nem existam.

**Pronto quando:** `RESULTADO: PLANTA BOA`, e na linha de base cada checagem existe e falha porque a obra falta. A que já passa está explicada.

## 2. Aprove a planta

Mostre ao usuário o desenho de `planta.py mapa <planta>` (a grade por camada, ou a lista de lugares), as partes em tabela curta (id, endereço, o que é, como se confere) e o que ficou de fora. Espere o ok. É o momento barato de mudar: depois, cada mudança desfaz obra.

**Pronto quando:** o usuário aprovou esta versão. Se ele já tinha aprovado a planta ou pediu para seguir sem parar, registre isso e continue.

## 3. Construa por parte

Gere o plano do `goal-loop` a partir da planta e siga a skill `goal-loop` com ele:

```bash
python <pasta-da-skill>/scripts/planta.py itens docs/plantas/<nome>.json
```

O comando escreve `.goal/features.json`, onde fica o estado de cada parte, e imprime o `done_check` e o `protected` para o `goal.json`. Não crie outra lista de estado. No `goal_guard.py init`, confira que a planta e os testes aparecem em `Frozen`: o que não está lá pode ser afrouxado no meio.

Se o `.goal/` for de uma obra anterior já fechada, `itens --nova` a guarda em `.goal-feitos/` e começa limpo. Estado e aprovação nunca passam de uma planta para outra.

Em cada volta, `planta.py estado` diz a próxima parte. Construa só ela, siga o ritual do `goal-loop` e marque com `goal_guard.py log --item <id> --passes`, que roda a checagem da parte.

Partes independentes podem ser construídas por subagents em paralelo, cada um com as suas linhas da planta (`parallel-harness` decide quando compensa). Só o coordenador mede e registra, uma parte por vez, porque o arquivo de estado é um só.

**Pronto quando:** `estado` não mostra `PRÓXIMA`. Se houver `BLOQUEADA`, ela espera o usuário: vá para a etapa 4 com o que está pronto e volte depois.

## 4. Julgue por endereço

`GOAL VERIFIED` quer dizer que as checagens passaram, não que o trabalho foi julgado. **Não feche o goal** (`close`) antes do juiz e do usuário: depois de fechado, uma reprovação não tem onde ser registrada.

Passe ao juiz a saída de `planta.py estado <planta> --completo`, o pedido do usuário nas palavras dele e o resultado. Peça um veredito **por id**. Um achado que não cabe em nenhuma parte é falta da planta, não da obra.

Para cada parte que não bate:

```bash
python <pasta-da-skill>/scripts/planta.py reprovar <planta> --parte <id> --quem juiz --motivo "<o que não bate>"
```

Só ela volta para a etapa 3. No fim, o `pronto` mede todas de novo e acusa a que quebrou por causa de outra.

Quando sobrar só `ESPERANDO O USUÁRIO`, encerre o turno com o que ele deve olhar, deixe o goal aberto e espere a resposta. Registre com `planta.py aprovar --frase` **somente** as palavras que ele escreveu. O comando não sabe quem o chamou, então a honestidade aqui é sua.

**Pronto quando:** há veredito para cada id, nenhuma parte reprovada está aberta e `goal_guard.py verify` imprime `RESULT: GOAL VERIFIED`. Aí sim, `goal_guard.py close --status done`.

## 5. Evolua o método

Rode `planta.py licoes <planta>`. As linhas com `A CHECAGEM NÃO PEGOU` valem mais: ali o método deixou passar um defeito. Para cada causa que pode se repetir, proponha **uma** mudança, no lugar mais perto do problema:

| O que a obra ensinou | Onde muda |
|---|---|
| A checagem deixou passar | checagem nova ou mais dura, provada contra o defeito |
| A planta não tinha onde dizer isso | campo ou índice novo no modelo da planta do projeto |
| Uma regra do projeto que ninguém tinha escrito | nó no brain do projeto |
| Vale para qualquer projeto | regra global ou esta skill |

Mudança no projeto segue o fluxo normal dele. Mudança em regra global ou em skill é **proposta** ao usuário com o caso que a motivou, nunca aplicada em silêncio. Erro que aconteceu uma vez e não tende a voltar não vira regra: regra demais também custa.

**Pronto quando:** cada lição tem destino, ou a frase "sem mudança" com o motivo.

## Mudou a planta no meio

Acontece, e é decisão do usuário. Com o ok dele: edite a planta, rode `itens --replanejar` e `goal_guard.py init --force`. Só reabrem, e perdem a aprovação, as partes que mudaram ou que usam um código do índice que mudou.
