# OpenNavdata

Dados brasileiros para simulação de voo. Não use para navegação real.

1. [OpenNavdata Acquisition](OpenNavdata%20Acquisition/README.md) consulta o DECEA, consolida o ciclo em um arquivo SQLite .ond e registra o diagnóstico em ond.log.
2. [OpenNavdata Distributor](OpenNavdata%20Distributor/README.md) lê somente a base .ond como fonte de navegação. Exporta nos formatos X-Plane 11.50+ e GNS430, com backup e restauração.

Execute o arquivo .bat da ferramenta correspondente. Com as pastas lado a lado, o Distributor encontra automaticamente a base gerada. Para uso independente, copie o arquivo actual.ond vigente para a pasta do Distributor. O download automático pelo Distributor ainda não foi implementado.

Em cada pasta, use Python 3.11+ e execute `python -m unittest -v` para testar.
