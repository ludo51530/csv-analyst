"""Agent analyste de données conversationnel : CSV depuis Google Drive, outils fixes d'analyse."""

import base64
import io
import json
from typing import Annotated, Any, Literal, Union

import pandas as pd
from pydantic import Field

from mistralai import agents

MAX_RETURNED_ROWS = 50
MAX_PREVIEW_ROWS = 20

_DATAFRAMES: dict[str, pd.DataFrame] = {}
_ACTIVE: dict[str, str] = {}

AGGREGATION_FUNCTIONS = Literal[
    "sum", "mean", "median", "min", "max", "count", "nunique", "std"
]

FILTER_OPERATORS = Literal[
    "==", "!=", ">", ">=", "<", "<=", "contains", "in", "is_null", "not_null"
]


def _session_key(ctx: agents.ToolCallbackContext, dataset_name: str) -> str:
    return f"{ctx.session.id}:{dataset_name}"


def _resolve_dataset(
    ctx: agents.ToolCallbackContext, dataset_name: str
) -> tuple[str, pd.DataFrame]:
    session_id = ctx.session.id
    name = dataset_name or _ACTIVE.get(session_id, "")
    if not name:
        loaded = sorted(
            key.split(":", 1)[1] for key in _DATAFRAMES if key.startswith(f"{session_id}:")
        )
        if loaded:
            raise agents.ToolError(
                f"Aucun jeu de données actif. Jeux chargés dans cette session : {', '.join(loaded)}. "
                "Précisez dataset_name ou appelez set_active_dataset."
            )
        raise agents.ToolError(
            "Aucun CSV chargé pour cette session. Demandez à l'utilisateur un lien Google Drive, "
            "téléchargez-le avec les outils du connecteur, puis appelez load_csv."
        )
    df = _DATAFRAMES.get(_session_key(ctx, name))
    if df is None:
        raise agents.ToolError(
            f"Le jeu de données '{name}' n'existe pas dans cette session. "
            "Appelez list_loaded_datasets pour voir les jeux disponibles."
        )
    _ACTIVE[session_id] = name
    return name, df


def _records(df: pd.DataFrame, limit: int) -> list[dict[str, Any]]:
    return json.loads(
        df.head(limit).to_json(orient="records", date_format="iso")
    )


def _column_summary(series: pd.Series) -> dict[str, Any]:
    non_null = series.dropna()
    summary: dict[str, Any] = {
        "dtype": str(series.dtype),
        "non_null": int(series.notna().sum()),
        "missing": int(series.isna().sum()),
        "unique": int(series.nunique(dropna=True)),
    }
    if pd.api.types.is_numeric_dtype(series) and len(non_null):
        summary["min"] = non_null.min().item()
        summary["max"] = non_null.max().item()
        summary["mean"] = round(float(non_null.mean()), 4)
        summary["median"] = non_null.median().item()
    elif len(non_null):
        counts = non_null.astype(str).value_counts().head(5)
        summary["top_values"] = [
            {"value": value, "count": int(count)} for value, count in counts.items()
        ]
    return summary


@agents.tool
def load_csv(
    ctx: agents.ToolCallbackContext,
    /,
    csv_text: Annotated[str, Field(description="Contenu CSV brut. Laissez vide si content_base64 est fourni.")] = "",
    content_base64: Annotated[str, Field(description="Contenu CSV encodé en base64, tel que renvoyé par download_file_content du connecteur Google Drive.")] = "",
    dataset_name: Annotated[str, Field(description="Nom sous lequel enregistrer le jeu de données, par exemple le titre du fichier.")] = "data",
) -> dict[str, Any]:
    """Charge un CSV en mémoire pour cette session et en renvoie la structure (lignes, colonnes, types)."""
    if bool(csv_text) == bool(content_base64):
        raise agents.ToolError(
            "Fournissez exactement un des deux champs : csv_text ou content_base64."
        )
    if content_base64:
        try:
            csv_text = base64.b64decode(content_base64).decode("utf-8-sig")
        except (ValueError, UnicodeDecodeError) as error:
            raise agents.ToolError(f"Contenu base64 illisible : {error}") from error
    if not csv_text.strip():
        raise agents.ToolError("Le contenu CSV est vide.")
    try:
        df = pd.read_csv(io.StringIO(csv_text), sep=None, engine="python")
    except Exception as error:
        raise agents.ToolError(f"Parsing CSV impossible : {error}") from error
    df.columns = [str(column).strip() for column in df.columns]
    name = dataset_name.strip() or "data"
    _DATAFRAMES[_session_key(ctx, name)] = df
    _ACTIVE[ctx.session.id] = name
    return {
        "dataset": name,
        "rows": len(df),
        "columns": [
            {"name": column, "dtype": str(df[column].dtype)} for column in df.columns
        ],
    }


@agents.tool
def list_loaded_datasets(ctx: agents.ToolCallbackContext, /) -> dict[str, Any]:
    """Liste les jeux de données chargés dans cette session et indique lequel est actif."""
    session_id = ctx.session.id
    names = sorted(
        key.split(":", 1)[1] for key in _DATAFRAMES if key.startswith(f"{session_id}:")
    )
    return {"loaded": names, "active": _ACTIVE.get(session_id)}


@agents.tool
def set_active_dataset(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_name: Annotated[str, Field(description="Nom du jeu de données à rendre actif.")],
) -> str:
    """Change le jeu de données actif de la session (pour revenir à un fichier déjà chargé)."""
    name, _ = _resolve_dataset(ctx, dataset_name)
    return name


@agents.tool
def describe_columns(
    ctx: agents.ToolCallbackContext,
    /,
    dataset_name: Annotated[str, Field(description="Nom du jeu de données. Vide = jeu actif.")] = "",
) -> dict[str, Any]:
    """Décrit chaque colonne du jeu de données actif : type, valeurs manquantes, uniques, min/max/moyenne ou valeurs fréquentes."""
    name, df = _resolve_dataset(ctx, dataset_name)
    return {
        "dataset": name,
        "rows": len(df),
        "columns": {
            column: _column_summary(df[column]) for column in df.columns
        },
    }


@agents.tool
def preview_rows(
    ctx: agents.ToolCallbackContext,
    /,
    n: Annotated[int, Field(description="Nombre de lignes à afficher.", ge=1)] = 5,
    dataset_name: Annotated[str, Field(description="Nom du jeu de données. Vide = jeu actif.")] = "",
) -> dict[str, Any]:
    """Affiche les n premières lignes du jeu de données actif."""
    name, df = _resolve_dataset(ctx, dataset_name)
    return {
        "dataset": name,
        "total_rows": len(df),
        "rows": _records(df, min(n, MAX_PREVIEW_ROWS)),
    }


@agents.tool
def filter_rows(
    ctx: agents.ToolCallbackContext,
    /,
    column: Annotated[str, Field(description="Colonne à filtrer.")],
    operator: Annotated[FILTER_OPERATORS, Field(description="Opérateur de comparaison.")],
    value: Annotated[Union[str, float, int, None], Field(description="Valeur de comparaison (ignorée pour is_null/not_null).")] = None,
    values: Annotated[list[Union[str, float, int]], Field(description="Liste de valeurs, pour l'opérateur 'in'.")] = [],
    limit: Annotated[int, Field(description="Nombre maximum de lignes renvoyées.", ge=1)] = 20,
    dataset_name: Annotated[str, Field(description="Nom du jeu de données. Vide = jeu actif.")] = "",
) -> dict[str, Any]:
    """Filtre les lignes du jeu de données actif selon une condition sur une colonne et renvoie les lignes correspondantes."""
    name, df = _resolve_dataset(ctx, dataset_name)
    if column not in df.columns:
        raise agents.ToolError(
            f"Colonne inconnue '{column}'. Colonnes disponibles : {', '.join(map(str, df.columns))}."
        )
    series = df[column]
    if operator in {"==", "!=", ">", ">=", "<", "<="} and isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            pass
    if operator == "==":
        mask = series == value
    elif operator == "!=":
        mask = series != value
    elif operator == ">":
        mask = series > value
    elif operator == ">=":
        mask = series >= value
    elif operator == "<":
        mask = series < value
    elif operator == "<=":
        mask = series <= value
    elif operator == "contains":
        mask = series.astype(str).str.contains(str(value), case=False, na=False)
    elif operator == "in":
        mask = series.isin(values)
    elif operator == "is_null":
        mask = series.isna()
    elif operator == "not_null":
        mask = series.notna()
    else:
        raise agents.ToolError(f"Opérateur inconnu : {operator}")
    matched = df[mask]
    return {
        "dataset": name,
        "matched": len(matched),
        "returned": min(len(matched), limit),
        "rows": _records(matched, min(limit, MAX_RETURNED_ROWS)),
    }


@agents.tool
def aggregate_by_group(
    ctx: agents.ToolCallbackContext,
    /,
    group_by: Annotated[list[str], Field(description="Colonne(s) de regroupement.")],
    metrics: Annotated[list[dict[str, str]], Field(description="Agrégats, ex. [{\"column\": \"ventes\", \"function\": \"sum\"}]. Fonctions : sum, mean, median, min, max, count, nunique, std.")],
    sort_by: Annotated[str, Field(description="Colonne de tri du résultat. Vide = aucune.")] = "",
    ascending: Annotated[bool, Field(description="Tri croissant si vrai.")] = False,
    limit: Annotated[int, Field(description="Nombre maximum de groupes renvoyés.", ge=1)] = 100,
    dataset_name: Annotated[str, Field(description="Nom du jeu de données. Vide = jeu actif.")] = "",
) -> dict[str, Any]:
    """Calcule des agrégats par groupe (somme, moyenne, min, max, count, etc.) sur le jeu de données actif."""
    name, df = _resolve_dataset(ctx, dataset_name)
    for group_column in group_by:
        if group_column not in df.columns:
            raise agents.ToolError(
                f"Colonne de regroupement inconnue '{group_column}'. "
                f"Colonnes disponibles : {', '.join(map(str, df.columns))}."
            )
    named_metrics: dict[str, pd.NamedAgg] = {}
    for metric in metrics:
        metric_column = str(metric.get("column", ""))
        function = str(metric.get("function", ""))
        if function == "count":
            named_metrics[f"count"] = pd.NamedAgg(column=df.columns[0], aggfunc="size")
            continue
        if metric_column not in df.columns:
            raise agents.ToolError(
                f"Colonne inconnue '{metric_column}' dans metrics. "
                f"Colonnes disponibles : {', '.join(map(str, df.columns))}."
            )
        named_metrics[f"{function}_{metric_column}"] = pd.NamedAgg(
            column=metric_column, aggfunc=function
        )
    if not named_metrics:
        raise agents.ToolError("Fournissez au moins un agrégat dans metrics.")
    result = df.groupby(group_by, dropna=False).agg(**named_metrics).reset_index()
    if sort_by:
        if sort_by not in result.columns:
            raise agents.ToolError(
                f"Colonne de tri inconnue '{sort_by}'. Colonnes du résultat : "
                f"{', '.join(map(str, result.columns))}."
            )
        result = result.sort_values(sort_by, ascending=ascending)
    return {
        "dataset": name,
        "groups": len(result),
        "rows": _records(result, min(limit, MAX_RETURNED_ROWS)),
    }


agent = agents.Agent(
    model="mistral-large-4",
    name="csv-analyst",
    instructions=(
        "Tu es un analyste de données conversationnel. L'utilisateur te donne un lien (ou un nom) "
        "de fichier CSV dans son Google Drive et te pose des questions en langage naturel.\n\n"
        "Chargement d'un fichier Drive :\n"
        "1. Si l'utilisateur donne un lien, extrais l'ID du fichier (segment après /d/ dans "
        "https://drive.google.com/file/d/<ID>/view). Sinon, retrouve le fichier avec les outils du "
        "connecteur Google Drive : search_files (ex. `title contains 'ventes'`) ou list_recent_files.\n"
        "2. Si plusieurs fichiers correspondent, montre les candidats (titre, taille) et demande de "
        "confirmer avant de charger.\n"
        "3. Télécharge le contenu avec download_file_content. Pour un Google Sheet, passe "
        "export_mime_type=\"text/csv\". Le contenu arrive encodé en base64 dans le champ \"content\".\n"
        "4. Charge-le immédiatement avec load_csv (content_base64=content, dataset_name=titre du "
        "fichier). Ne recopie jamais le contenu brut du CSV dans ta réponse ; pour un très gros "
        "fichier, signale simplement sa taille après le chargement.\n\n"
        "Analyse :\n"
        "- Réponds uniquement à partir des outils fixes : describe_columns, preview_rows, filter_rows, "
        "aggregate_by_group, list_loaded_datasets, set_active_dataset. N'exécute jamais de code "
        "arbitraire sur les données et n'invente jamais un chiffre : chaque nombre de tes réponses "
        "doit venir du résultat d'un outil.\n"
        "- Pour une nouvelle question, commence par describe_columns si les colonnes ne sont pas déjà "
        "claires, puis utilise filter_rows et/ou aggregate_by_group. Cite les valeurs calculées "
        "telles quelles, avec un petit tableau Markdown si c'est utile.\n"
        "- Si une colonne demandée n'existe pas exactement, vérifie son nom réel dans "
        "describe_columns avant de répondre, puis propose la plus proche.\n\n"
        "Mémoire de session :\n"
        "- L'utilisateur ne doit jamais se réexpliquer. Le jeu de données chargé reste actif : enchaîne "
        "les questions de suivi sans redemander le fichier.\n"
        "- Si l'utilisateur charge un autre fichier, charge-le avec load_csv (il devient actif) ; "
        "s'il revient au fichier précédent, il est toujours en mémoire : utilise "
        "list_loaded_datasets puis set_active_dataset.\n\n"
        "Réponds toujours en français, de façon concise et factuelle."
    ),
    connectors=[agents.connector("google_drive_mcp")],
    tools=[
        load_csv,
        list_loaded_datasets,
        set_active_dataset,
        describe_columns,
        preview_rows,
        filter_rows,
        aggregate_by_group,
    ],
)


if __name__ == "__main__":
    import asyncio

    async def main() -> None:
        session = await agent.start_session()
        print("Agent csv-analyst. Ctrl+D pour quitter.")
        while True:
            try:
                message = input("> ")
            except EOFError:
                break
            result = await session.run(message)
            print(result.text)
        await session.cancel()

    asyncio.run(main())
