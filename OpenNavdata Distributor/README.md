# OpenNavdata Distributor

Somente para simulação. Instale as dependências com `python -m pip install -r requirements.txt` e execute `OpenNavdata Distributor.bat`. A interface procura a base `actual.ond` vigente primeiro na própria pasta e depois em `OpenNavdata Acquisition\actual_cycle`. Verificar ciclo repete a leitura local. Não há cliente HTTP nem credenciais neste aplicativo.

Use **+** para adicionar destinos e **×** para remover uma configuração. Escolha uma pasta diferente para cada formato. As preferências são salvas em `%APPDATA%\OpenNavdata\config.json`. Atualizar tudo ignora destinos vazios, duplicados e atualizados.

Quando os ciclos coincidem, **Forçar Atualização** repete a exportação somente no destino escolhido. Como em qualquer atualização, a cópia em `backup` é substituída pelos arquivos atuais do destino.

## Cobertura e substituição

**A exportação nativa substitui earth_fix.dat, earth_nav.dat, earth_awy.dat, cycle.json, CIFP.log e os arquivos CIFP gerados na pasta selecionada.** Antes de atualizar, o programa copia os arquivos existentes para a subpasta `backup` do destino. Cada atualização substitui a cópia anterior. Feche o simulador e clique em **Restaurar** para repor somente os arquivos copiados. Arquivos criados pela primeira vez permanecem no destino. O botão fica desativado se a cópia estiver vazia ou incompleta.

A base exportada é regional e parcial. Substituir dados mundiais remove cobertura fora do Brasil e pode deixar procedimentos incompatíveis, inclusive impedindo o carregamento do simulador. Teste em uma pasta separada. Os arquivos user_ anteriores permanecem intactos e podem ter prioridade. A pasta nativa é Custom Data, fora do GNS430.

O exportador filtra pontos pela [malha intermediária do IBGE](https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR?formato=application/vnd.geo+json&qualidade=intermediaria). A costa e as fronteiras são aproximadas.

- earth_fix.dat usa XPFIX1101 para pontos ICAO de rota e fixos terminais referenciados nos procedimentos.
- earth_nav.dat usa XPNAV1150 para VOR e NDB operacionais com dados suficientes. Assume ENRT e classes 40 e 50, respectivamente. Usa variação magnética como aproximação da declinação do VOR.
- earth_awy.dat segue [XPAWY1100](https://developer.x-plane.com/wp-content/uploads/2016/10/XP-AWY1100-Spec.pdf). Inclui trechos abertos com ambas as extremidades exportadas. Usa o maior valor entre limite inferior e altitude mínima em rota, com teto limitado a FL600. Não representa restrições de horários ou níveis alternados.

### Procedimentos nativos

Selecione **X-Plane 11.50+** e a pasta `Custom Data`. Use **Forçar Atualização** se o ciclo já estiver instalado. O aplicativo cria `CIFP/<ICAO>.dat` com registros SID, STAR, APPCH (IAC) e RWY conforme a estrutura [XP CIFP 1102](https://developer.x-plane.com/wp-content/uploads/2019/01/XP-CIFP1101-Spec.pdf). Consulte `CIFP.log` para ver totais de blocos, transições e omissões.

A conversão experimental substitui o arquivo inteiro de cada aeródromo convertido, mesmo com cobertura parcial. Arquivos sem substituto permanecem no destino. Tabelas incompletas, conflitos de identificação, arcos AF/RF e fixos não resolvidos podem causar omissões. A distância de deslocamento da cabeceira é estimada pela diferença entre comprimento e LDA quando disponível. A base nativa ainda não gera os transmissores ILS e DME em earth_nav.dat. A presença de uma aproximação no arquivo não garante o funcionamento das radioajudas nem sua aceitação no simulador.

## X-Plane GNS430 e aeronaves compatíveis

Adicione um destino com **+**, escolha a opção que começa com X-Plane GNS430 e selecione a pasta `Custom Data\GNS430\navdata`. Mantenha esse destino separado da pasta nativa. A exportação substitui Airports.txt, ATS.txt, Navaids.txt, Waypoints.txt, cycle.json e cycle_info.txt, com backup e restauração dos arquivos anteriores.

O pacote é parcial. Inclui aeródromos com coordenadas de cabeceira disponíveis, pistas, frequências ILS associadas, VOR/NDB, fixos e aerovias. Na ausência de rumo magnético, usa a numeração da pista para aproximá-lo. O rumo da pista também é usado para o curso do ILS. Os trechos de aerovias podem ter lacunas devido ao recorte territorial.

A atualização GNS430 lê as tabelas charts e procedures da base OND e gera arquivos `Proc/ICAO.txt` com blocos SID, STAR, APPTR e FINAL. Use **Forçar Atualização** se já instalou o ciclo sem os procedimentos. Os arquivos substituídos entram em `backup/Proc`. Restaurar repõe os arquivos da cópia e mantém os que não existiam antes.

**A conversão é experimental e parcial.** Cada arquivo gerado substitui integralmente o arquivo daquele aeródromo. Procedimentos omitidos deixam de aparecer nesse arquivo. Se nenhum bloco for convertido para um aeródromo, o arquivo anterior permanece. Consulte `Proc.log` na pasta de destino para ver os totais de blocos e as omissões por carta. Transições também contam como blocos. Teste em uma pasta separada antes de usar no simulador.

A conversão usa as coordenadas das cabeceiras e dos identificadores únicos do OND, incluindo fixos costeiros associados a cartas brasileiras. A ferramenta ignora procedimentos com pernas não suportadas, como AF e RF, ou com dados insuficientes. O formato legado foi inferido de exemplos. A conversão interpreta R como limite inferior, usa 4,3 NM para esperas de um minuto e deixa em zero campos de radial e distância auxiliar não calculados. A codificação não garante equivalência operacional.

Execute `python -m unittest -v` para testar.

