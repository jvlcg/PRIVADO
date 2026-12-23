# Suíte de conformidade do contrato de bolso

As provas que qualquer implementação do contrato de bolso do Cofre tem de passar: o laboratório, o produto ou o Cofre de bolso que o Estúdio leva. Quem passa pode ser trocado por outro sem que o programa que usa perceba.

A pasta se basta. Só precisa do Python 3.11 ou mais novo, sem instalar nada.

| Arquivo | O que é |
| --- | --- |
| `conformidade.py` | a suíte |
| `contrato-de-bolso.json` | a especificação: rotas, erros, papéis e prioridades. É gerada por `dev\ferramentas\contrato.py --gravar` |
| `lista-unica.schema.json` | o esquema da lista única de modelos (`GET /api/lista`) |

O texto do contrato está em `docs\CONTRATO-DE-BOLSO.md`, e o da lista, em `docs\LISTA-UNICA.md`.

## Rodar

```
python conformidade.py
python conformidade.py --central http://127.0.0.1:PORTA
python conformidade.py --nivel b --chave-arquivo CAMINHO-DA-CHAVE
python conformidade.py --json relatorio.json
python conformidade.py --provas
```

- **Nível a** (o padrão): sem carregar modelo. Confere rotas, campos, erros, pedido de outro site, chave, reserva da placa e que nenhuma rota responde com redirecionamento. Leva segundos e não usa a placa.
- **Nível b:** o nível a e mais as provas com modelo: vetores, conversa, raciocínio com limite, ferramenta, imagem e medida. Carrega os modelos dos papéis, cerca de um minuto de placa.

A chave vem de `--chave-arquivo` (primeira linha do arquivo) ou de uma variável de ambiente (`--chave-env NOME`; o padrão é `COFRE_CHAVE`). Ela nunca é mostrada nem vai para o relatório.

O programa termina com código 0 se nada falhou, 1 se algo falhou e 2 se o pedido veio errado.

## O que a suíte faz com a máquina

- No nível a, ela faz reservas pequenas e curtas na placa e as libera em seguida. Numa das provas ela reserva quase a placa inteira por um instante, para conferir a recusa. Rode com a placa parada.
- No nível b, ela pede a placa pela reserva antes de carregar modelo, tira da memória só o que ela mesma carregou e libera a reserva no fim. Se há reserva de outro programa, ela pula as provas com modelo. Se a placa tem um pouco menos livre que o tamanho dos modelos (a área de trabalho também usa vídeo), ela reserva o que há; com menos da metade livre, ela pula.
- Ela nunca liga nem desliga serviço.
- Ctrl+C para no meio: o que já foi conferido é mostrado, a reserva é liberada e o que ela carregou sai da memória.

## Ler o resultado

Cada prova termina em `passou`, `falhou` ou `pulado`.

- `falhou`: a implementação não seguiu o contrato. A linha de baixo diz o quê.
- `pulado`: não deu para conferir agora, e não é defeito da implementação. Exemplos: servidor de modelos desligado, placa ocupada, suíte rodando sem chave.

Uma implementação está conforme quando nenhuma prova falha nos dois níveis, com o servidor de modelos ligado e a chave dada.

## Para quem implementa o contrato

- A suíte lê os dois endereços no campo `enderecos` de `GET /api/contrato?perfil=bolso`. Podem ser portas diferentes ou a mesma.
- O campo `autenticacao.central` diz se a central pede chave: `chave` ou `opcional`. A suíte confere o que a implementação declara.
- A versão declarada em `/health` tem de ser igual ou mais nova que o campo `minimo` da especificação.
