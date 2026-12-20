# OpenNavdata Acquisition

Use Python 3.11+ e instale as dependências nesta pasta com `python -m pip install -r requirements.txt`. No Windows, execute `.\configurar.ps1` para cadastrar as credenciais do AISWEB na primeira instalação. Também é possível usar as variáveis AISWEB_KEY e AISWEB_PASS. Mantenha o arquivo .aiskey privado.

Abra **OpenNavdata Acquisition.bat** ou execute `python acquisition.py`. A ferramenta determina o ciclo pela data UTC, consulta o AISWEB quando faltam dados e reutiliza o cache do ciclo nas execuções seguintes. A primeira aquisição pode demorar vários minutos. Se faltarem PDFs, execute novamente para retomar.

O arquivo **actual.ond** usa SQLite versão de esquema 2. Inclui o inventário AIXM em features, a malha brasileira em territory, as cartas SID, STAR e IAC em charts e os blocos de procedimentos em procedures. Cada bloco conserva a página, o título, o número de linhas candidatas e as pernas em JSON. Somente o .ond precisa ser transferido ao Distributor.

O **ond.log** corresponde à última geração concluída. Lista o inventário antes dos filtros de exportação, a cobertura por tipo e as discrepâncias por aeródromo, carta e sequência quando aplicável. Uma carta pode abranger vários procedimentos. A extração experimental depende de texto no PDF e pode omitir linhas ou títulos. O Distributor converte os blocos compatíveis para Proc e registra as omissões em Proc.log.

O ZIP, o SQLite intermediário .ais-AAAA.sqlite, os PDFs e a análise em cartas/AAAA são privados do Acquisition. A ferramenta cria a subpasta `actual_cycle` e grava nela `actual.ond` e `ond.log`. O cache não detecta revisões do catálogo durante o mesmo ciclo. Use somente para simulação de voo.
