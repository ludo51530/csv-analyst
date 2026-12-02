# csv-analyst

Agent analyste de données conversationnel, construit avec le [Mistral Agents SDK](https://docs.mistral.ai/studio/agents/getting-started/quickstart).

Vous lui donnez un lien vers un fichier CSV de votre Google Drive et vous lui posez vos questions en langage naturel. Il utilise la connexion Google Drive du compte qui ouvre la session pour récupérer le fichier, puis répond avec des chiffres réels calculés par des outils fixes (aucune exécution de code arbitraire). Les questions de suivi se font dans la même conversation : le fichier chargé et le fil de discussion restent en mémoire de session.

## Outils de l'agent

| Outil | Rôle |
| --- | --- |
| `load_csv` | Charge un CSV (texte ou base64) en mémoire de session |
| `describe_columns` | Type, manquants, uniques, min/max/moyenne ou valeurs fréquentes par colonne |
| `preview_rows` | Aperçu des n premières lignes |
| `filter_rows` | Filtre de lignes (==, !=, >, >=, <, <=, contains, in, is_null, not_null) |
| `aggregate_by_group` | Agrégats par groupe (sum, mean, median, min, max, count, nunique, std) |
| `list_loaded_datasets` / `set_active_dataset` | Gestion des fichiers chargés dans la session |

Les données des fichiers Google Drive sont récupérées via le connecteur `google_drive_mcp`, avec la connexion de l'utilisateur de la session : chacun interroge son propre Drive.

## Développement local

```bash
uv sync
export MISTRAL_API_KEY="<votre-clé>"
uv run python main.py      # boucle de chat locale
# ou
uv run agents chat
```

## Déploiement géré (Mistral Cloud)

Le projet doit être poussé sur un dépôt GitHub (le connecteur GitHub doit être connecté dans Mistral Studio) :

```bash
git push
uv run agents deploy
```

L'agent agit pour l'utilisateur de la session (connecteur Drive), le déploiement est donc durci par défaut. Ensuite :

```bash
uv run agents chat csv-analyst      # chat avec l'agent déployé
uv run agents logs csv-analyst      # logs
```

`agents deploy` affiche aussi un lien Vibe Code Web pour discuter avec l'agent déployé depuis le navigateur.
