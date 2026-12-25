# Formato da planta

Um JSON por obra, em `docs/plantas/<nome>.json`. Ele guarda só definição. O estado fica em `.goal/features.json`.

## Modelo

```json
{
  "nome": "Casa de Jonas",
  "objetivo": "O jogador entende quem mora ali e anda sem travar",
  "enderecos": {
    "grade": "A1:D3",
    "vazios": {"C2:C3": "passagem livre até a porta"}
  },
  "indices": {
    "textura": {"T01": "res://tex/barro.png", "T02": "res://tex/madeira.png"}
  },
  "partes": [
    {
      "id": "piso",
      "endereco": "A1:D3",
      "camada": "piso",
      "o_que": "Chão de barro batido",
      "usa": ["textura:T01"],
      "motivo": "Casa pobre do sertão",
      "check": "python tools/medir.py piso"
    },
    {
      "id": "cama",
      "endereco": "A1:B1",
      "camada": "movel",
      "o_que": "Cama de casal, 1,40 x 1,90",
      "usa": ["textura:T02"],
      "motivo": "Jonas acorda nela na primeira cena",
      "depende_de": ["piso"],
      "check": "python tools/medir.py cama",
      "aprovacao": "usuario",
      "olhar": "A cama parece velha e usada, e o lado livre dá passagem",
      "resultado": ["models/cama.glb", "shaders/madeira.gdshader", "tex/madeira.png"]
    }
  ]
}
```

A conferência aceita um lugar quando **alguma** parte o cobre. Aqui o piso cobre a grade toda, então ela não acusa as células sem móvel. Quem mostra isso é o `planta.py mapa`, camada por camada:

```
Camada: movel
     A  B  C  D
  1 02 02  .  .
  2  .  . --  .
  3  .  . --  .
```

## Campos

| Campo | Regra |
|---|---|
| `enderecos.grade` | `"A1:F8"`. As partes usam célula (`"B2"`), faixa (`"B2:C4"`) ou lista delas |
| `enderecos.lista` | Alternativa à grade: todos os lugares que existem (arquivos, regiões, seções) |
| `enderecos.vazios` | `{lugar: motivo}` para o que fica sem parte de propósito |
| `indices` | `{tabela: {código: descrição}}`. A parte aponta com `"usa": ["tabela:código"]`. Mudar a descrição reabre as partes que usam o código |
| `id` | Estável. Não troque o id de uma parte no meio da obra |
| `endereco`, `o_que`, `motivo` | Obrigatórios |
| `check` | Comando, a partir da raiz do projeto, que sai com 0 só quando a parte está certa |
| `aprovacao`, `olhar` | `"usuario"` e o que ele deve olhar. Com `check`, a medida vem antes da aprovação |
| `resultado` | Arquivos (aceita `*` e `**`) que fazem o que o usuário vê: modelo, textura, shader, CSS. Se um deles mudar depois da aprovação, ela vence e o usuário olha de novo. Liste também os arquivos citados em `indices`: eles não entram sozinhos. `**` não alcança arquivo oculto. Sem este campo, a conferência avisa |
| `camada` | Opcional. Duas partes na mesma camada e no mesmo lugar são acusadas |
| `depende_de` | Ids que precisam estar medidos antes |
| `nota` | Comentário livre. Qualquer outro nome de campo é acusado, para pegar erro de digitação |

## Endereço por tipo de trabalho

| Trabalho | Endereços | Índices | Checagem típica |
|---|---|---|---|
| Casa, cenário | grade de células | texturas, modelos | medida, colisão, raio |
| Tela | lista de regiões por estado (`topo`, `lista/vazia`, `lista/erro`) | tokens de design, textos | teste do componente, contraste |
| Código | lista de arquivos ou módulos | contratos, tipos, eventos | teste do item |
| Texto, aula | lista de seções | fontes | contagem, link e fonte citada; o resto, o usuário |

### Quando o lugar não cabe na grade

- **Empilhado ou no alto** (quadro na parede, telhado, prateleira): use `camada` por altura (`piso`, `movel`, `parede`, `teto`).
- **Curvo ou em diagonal:** liste as células que a peça toca e ponha a medida exata em `o_que`. A célula diz onde procurar, não o contorno.
- **Várias peças num arquivo só:** a parte continua sendo a peça, e a checagem mede a peça dentro do arquivo. Como todas têm o mesmo `resultado`, mexer no arquivo vence a aprovação de todas. Se isso incomodar, separe os arquivos antes da obra.

## Exemplo em código

```json
{
  "nome": "Exportar pedidos em CSV",
  "objetivo": "O lojista baixa os pedidos filtrados",
  "enderecos": {"lista": ["src/csv.py", "src/filtro.py", "src/rota.py"]},
  "indices": {"contrato": {"C1": "Pedido = {id, cliente, total em centavos}"}},
  "partes": [
    {"id": "csv", "endereco": "src/csv.py", "o_que": "Pedido vira linha CSV com aspas certas",
     "usa": ["contrato:C1"], "motivo": "Nome de cliente tem vírgula",
     "check": "python -m unittest tests.test_csv"},
    {"id": "filtro", "endereco": "src/filtro.py", "o_que": "Filtra por data, com os dois dias inclusos",
     "usa": ["contrato:C1"], "motivo": "O lojista fecha o caixa por dia",
     "check": "python -m unittest tests.test_filtro"},
    {"id": "rota", "endereco": "src/rota.py", "o_que": "Junta filtro e CSV e devolve o arquivo",
     "motivo": "É o que o botão chama", "depende_de": ["csv", "filtro"],
     "check": "python -m unittest tests.test_rota"}
  ]
}
```

## Tamanho certo de uma parte

- Uma parte é o menor pedaço que dá para **conferir e refazer sozinho**. Se reprovar metade dela faz sentido, são duas.
- Se duas partes só passam juntas, são uma.
- O id diz **o que** é (`cama`), e o endereço diz **onde** (`A1:B1`). Não faça id que pareça endereço: a peça muda de lugar, e o id não pode mudar.
- Passou de umas 30 partes? Faça uma planta por ambiente, tela ou módulo.
