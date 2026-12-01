# LPU Única: Match Contextual

O **Match Contextual** é a funcionalidade da LPU Única que reconhece itens equivalentes entre fornecedores
pelo contexto técnico, e não pelo texto ou pelo código do item. Ela equaliza as propostas de três fornecedores (por fase) e gera o resultado `BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>` (Excel com 7 abas, relatório HTML e JSON). O Excel tem as abas: Resumo Executivo,
Comparativo por fase, Itens Exclusivos, Divergências Técnicas, Validação Humana e Rastreabilidade.

## Como funciona

```
base (.xlsx/.csv) ──► loader ──► modelo de linguagem, por fase ──► consolidação em Python ──► JSON ──► Excel + HTML
                      hierarquia   agrupa ids equivalentes          valores da base, menor preço,
                      por id_item  e classifica                     conciliação, verificações
```

- **O modelo só agrupa ids.** Ele classifica equivalência, cobertura e comparabilidade e escreve a justificativa.
  Preços, quantidades e descrições são copiados da base pelo Python. Por isso não há como o modelo inventar números.
- **Proteções determinísticas** ([lpu_unica/consolidar.py](lpu_unica/consolidar.py)): cada registro fica em um único lugar
  (grupo, excluído ou agregador). Ids duplicados, inexistentes ou de outra fase são descartados com alerta. Registros
  esquecidos pelo modelo viram grupos "não classificados", com validação humana. Unidades diferentes bloqueiam a
  comparação direta. Valor ausente fica vazio, nunca zero.
- **Hierarquia**: registros com itens subordinados que têm valor (categorias e subtotais) não entram na comparação. O valor
  declarado deles é conciliado com a soma dos filhos. A linha de total geral é conciliada com a soma dos itens analisados.
- **Menor preço** só é apontado em grupos `EQUIVALENTE`/`EQUIVALENCIA_COMPOSTA`, de duas formas: comparação direta
  (mesma unidade, preço unitário) ou por composição (valor total completo).
- **Paralelismo**: as fases rodam ao mesmo tempo. Uma fase com mais de `paralelizar_acima` registros (padrão 80) é
  analisada em duas etapas: uma chamada curta classifica a disciplina de cada registro e, em seguida, uma chamada por
  disciplina roda em paralelo. `max_paralelo` limita as chamadas simultâneas.
  Na base de exemplo, o tempo foi de ~125 s (em série) para 90 s (fases em paralelo) e 54 s (com divisão por disciplina).
  A divisão gasta ~40% mais tokens e não vê equivalências entre disciplinas diferentes; por isso, só é ativada em fases grandes.
- **Checkpoints**: cada chamada concluída fica salva na hora em `saida/BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>/cache_llm/`, e cada fase concluída em
  `checkpoints/`. Durante a execução, `progresso.json` mostra o andamento. Se algo falhar (queda, erro ou limite da API),
  as outras chamadas continuam e ficam salvas. Rodar o mesmo comando de novo refaz só o que faltou. `--refazer` ignora os
  checkpoints. Mudar o prompt, o modelo ou a base invalida apenas as chamadas afetadas.

Documentação do produto, com o fluxo de execução: [docs/index.html](docs/index.html).

## Uso

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
# chave em config/.secrets.toml  (anthropic_api_key = "...")

.venv/Scripts/python main.py                       # usa [execucao] do settings.toml ou o único arquivo em dados/
.venv/Scripts/python main.py dados/propostas.xlsx --abrir                 # analisa e abre o Excel
.venv/Scripts/python main.py --excel saida/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS.json   # só regenera o Excel e o HTML

# equivalente via módulo:
.venv/Scripts/python -m lpu_unica analisar dados/propostas.xlsx           # → saida/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS/
.venv/Scripts/python -m lpu_unica analisar dados/propostas.xlsx --aba Base --modelo anthropic:claude-sonnet-5-5
.venv/Scripts/python -m lpu_unica excel saida/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS/BASE_RESULTADO_MATCH_CONTEXTUAL_PROPOSTAS.json

# sem chamar o modelo (base e respostas fictícias de exemplo):
.venv/Scripts/python -m lpu_unica analisar exemplos/base_ficticia.csv --simulado exemplos/respostas_simuladas.json
```

Os resultados se chamam sempre `BASE_RESULTADO_MATCH_CONTEXTUAL_<NOME_DA_BASE>`, em maiúsculas e sem acentos: `base_ficticia.csv` gera
`BASE_RESULTADO_MATCH_CONTEXTUAL_BASE_FICTICIA`. A pasta `saida/BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>/` contém `BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>.xlsx` (7 abas),
`.html` (relatório em um único arquivo, para enviar aos stakeholders) e `.json` com o mesmo nome, além de
`progresso.json` e dos checkpoints. Pelo painel, os arquivos são baixados com esse mesmo nome.

## Painel web

```bash
.venv/Scripts/python main.py --painel                          # abre o painel no navegador (http://127.0.0.1:8000)
.venv/Scripts/python main.py dados/propostas.xlsx --painel     # analisa pelo terminal e abre o resultado no painel
```

O painel deriva do painel do Golden Dataset (mesmo tema, componentes e arquitetura: FastAPI + React/Vite servidos num
único processo). Ele tem três abas:

- **Executar**: escolha ou envie a base (arrastando o arquivo), a aba, o provedor/modelo, o effort, o paralelismo e
  "ignorar checkpoints". A execução aparece ao vivo:
  - as etapas do fluxo;
  - indicadores (chamadas, checkpoints, tokens);
  - uma ficha por fase;
  - a linha do tempo de cada chamada ao modelo (fila, execução, concluída, falhou);
  - o log.

  "Interromper" deixa terminar as chamadas em andamento; rodar de novo retoma dos checkpoints.
- **Resultado**:
  - indicadores gerais e, por fase, um cartão por fornecedor (valor analisado × declarado, % comparável, vezes com
    menor preço, excedente sobre o menor preço);
  - gráficos de equivalência, cobertura, comparabilidade e disciplinas;
  - tabelas filtráveis de grupos, oportunidades, exclusivos, validação humana e alertas. Clicar num grupo abre os
    itens originais de cada fornecedor.

  Botões de exportação: **Relatório HTML**, **Excel** e JSON.
- **Histórico**: todos os resultados em `saida/`, inclusive os gerados pelo `main.py`, com exportação.

O build do frontend (`web/dist`) é gerado na primeira vez que o painel sobe (precisa de Node/npm só nessa hora).
Desenvolvimento: `python -m lpu_unica.painel` em um terminal e `cd web && npm run dev` em outro.

## Dentro do Itaú (IARA GenAI)

1. Instale o SDK pelo Artifactory interno: `pip install iara_genai_sdk`.
2. Em `config/.secrets.toml`, descomente e preencha `iara_client_id` e `iara_client_secret`; o `iara_access_token` é
   opcional.
3. Pronto. Com as chaves da IARA presentes, a análise usa `[llm].modelo_iara` (padrão `iara:claude-opus-5-5`, pelo
   Bedrock), mesmo que a chave da Anthropic continue no arquivo. Fora do banco, sem as chaves da IARA, nada muda.

Para validar antes de rodar a base, use `python main.py --testar-conexao`: ele faz 1 chamada mínima com saída
estruturada.

- O ambiente (`dev`, `homol` ou `prod`), o backend e o catálogo de modelos ficam em `[llm.provider_options.iara]`.
- Para trocar o modelo ou reduzir o paralelismo só nesta máquina, copie `config/settings.itau.toml.example` para
  `config/settings.local.toml`.
- Se o backend recusar o `response_format` com schema, o provedor tenta sozinho `json_object` e depois o schema no
  prompt.
- Se o backend recusar o `reasoning_effort`, a chamada segue sem ele.

A base precisa ter, no mínimo, as colunas `fornecedor`, `fase` e `descricao`. Também são reconhecidas: `id`, `id_item`,
`especificacoes_do_edital`, `unidade_medida`, `qtd`, `valor_unitario` e `valor_total`, além de variações usuais
(`item`, `quantidade`, `preço unitário`...). Colunas extras são enviadas ao modelo como contexto. Números no formato
brasileiro (`1.234,56`) são detectados pelo arquivo inteiro.

As respostas do modelo ficam em `saida/BASE_RESULTADO_MATCH_CONTEXTUAL_<BASE>/cache_llm/`: rodar de novo a mesma base com o mesmo prompt não gera custo.

Configuração: [config/settings.toml](config/settings.toml) (modelo, effort, limites).
Prompt: [config/prompt_sistema.md](config/prompt_sistema.md).

## Testes

```bash
.venv/Scripts/python -m pytest -q
```

Os testes cobrem a leitura, a conciliação, as proteções contra erros do modelo e o Excel. Há também um teste que
recalcula todas as fórmulas com um motor independente (`pip install formulas`) e compara o resultado com os valores gravados.
