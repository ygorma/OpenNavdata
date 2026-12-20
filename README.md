<img width="985" height="585" alt="image" src="https://github.com/user-attachments/assets/3cfaae3b-b6fb-4dcf-b58a-a30ecc1c0a3c" />

# OpenNavdata Distributor

O **OpenNavdata Distributor** atualiza dados de navegação do Brasil para o X-Plane e aviões compatíveis com o formato GNS430 (Por enquanto). Com uma única base local, você pode atualizar várias instalações do simulador.

## Informações Importantes

**Somente para simulação de voo. Não use para navegação real.**
**Faça um backup do seu ciclo de navegação atual antes de utilizar o OpenNavdata.**
**A cobertura é regional e parcial. A exportação substitui arquivos inteiros, não apenas os registros brasileiros. Isso pode remover dados de outros países ou impedir que o simulador carregue. Antes da primeira instalação, faça uma cópia independente dos dados originais e teste a exportação em uma pasta vazia.**
**O programa foi feito exclusivamente em Vibe Coding e confesso que não olhei uma única linha de código, portanto use com segurança.**

## Primeira execução no Windows

1. Feche o simulador e abra OpenNavdata Distributor.exe. **A Release disponibilizada ao lado não exige Python, Git ou credenciais do DECEA.**
2. Na primeira execução, conecte-se à internet. O programa consulta o GitHub, baixa a base vigente e verifica sua integridade.
3. Aguarde **Base local atualizada.** Confira o número do ciclo AIRAC e as datas de vigência em UTC. Essa mensagem confirma apenas a atualização da base local. Os arquivos do simulador ainda não foram alterados.

Se estiver usando o código-fonte, instale o Python 3.11 ou superior. Abra um terminal na pasta `OpenNavdata Distributor`, execute `python -m pip install -r requirements.txt` e depois `python main.py`.

## Configurar os destinos

Clique em **+**, selecione o formato e use o seletor de pasta da linha para indicar o destino. Os caminhos abaixo são relativos à pasta de instalação do X-Plane.

Selecione a pasta indicada na segunda coluna, **não** a subpasta de procedimentos (Proc, CFIP). Para o formato nativo, por exemplo, escolha `C:\SteamLibrary\steamapps\common\X-Plane 11\Custom Data`.

Repita **+** para adicionar outras instalações, inclusive do mesmo formato. Use pastas distintas para formatos diferentes. O botão **×** remove o destino da lista, sem apagar os arquivos exportados. Você pode deixar a lista vazia.

## Instalar e atualizar

O ciclo exibido ao lado do botão de cada destino vem do arquivo `cycle.json` daquela pasta. Compare-o com o AIRAC exibido no topo da janela.

| Botão | Quando usar |
| --- | --- |
| **Verificar ciclo** | Consultar novamente a base publicada no GitHub, sem alterar os destinos. |
| **Instalar** | Fazer a primeira exportação quando a pasta ainda não contém `cycle.json`. |
| **Atualizar** | Substituir os dados de um destino cujo ciclo difere da base local. |
| **Forçar Atualização** | Reexportar apenas esse destino mesmo com o mesmo ciclo, por exemplo, após uma correção publicada dentro do AIRAC vigente. |
| **Atualizar tudo** | Instalar ou atualizar os destinos pendentes. Ignora entradas vazias, duplicadas ou já atualizadas. Fica desativado quando não há pendências. |

Mantenha o simulador fechado durante a gravação. Ao receber **Destinos de exportação atualizados!**, confira o ciclo de cada destino antes de reabrir o simulador.

A conversão de saídas (SID), chegadas (STAR) e aproximações (IAC) é experimental. Alguns procedimentos podem ser omitidos. Consulte `CIFP.log` ou `Proc.log` na pasta de destino para conferir o resultado.

## Restaurar a versão anterior

Antes de cada exportação, inclusive uma atualização forçada, o Distributor copia os arquivos que serão substituídos para a subpasta `backup` do destino. **Cada atualização substitui o backup anterior.**

Para desfazer a última substituição, feche o simulador e clique em **Restaurar** na linha correspondente. O programa repõe apenas os arquivos copiados. Arquivos criados pela primeira vez permanecem no destino. Se o backup estiver vazio ou incompleto, o botão ficará desativado.

## Base local e preferências

Ao iniciar ou ao clicar em **Verificar ciclo**, o Distributor compara o relatório remoto com o local. Só baixa a base se o relatório mudou ou se não houver uma cópia válida. Sem conexão, é possível exportar enquanto a base local estiver vigente.

Na versão compilada, pressione **Win + R** e cole um dos caminhos abaixo para abrir a pasta correspondente:

| Pasta | Conteúdo |
| --- | --- |
| `%LOCALAPPDATA%\OpenNavdata\Distributor` | `actual.ond` (base de navegação) e `ond.log` (relatório de atualização). |
| `%APPDATA%\OpenNavdata` | `config.json` (formatos e destinos salvos). |

Mover ou substituir o executável não apaga esses dados. Se não houver uma base vigente, verifique a conexão com o GitHub e clique em **Verificar ciclo** antes de tentar exportar novamente.
