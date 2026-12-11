"""Registro da receita congelada do worker como a receita vigente da API.

Receita gravada nunca muda (recipe_frozen_per_job): trocar modelo, voz ou parâmetro
cria uma receita com outro nome.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from avatar_api.config import Settings
from avatar_api.models import RenderRecipe, User, VideoJob


class RecipeLoadError(Exception):
    """Receita recusada, com mensagem em português pronta para o operador."""


def _max_script_chars(spec: dict[str, Any]) -> int:
    limits = spec.get("limits")
    value = limits.get("max_script_chars") if isinstance(limits, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise RecipeLoadError("A receita precisa de limits.max_script_chars inteiro positivo.")
    return value


def _validated(spec: Any) -> tuple[str, int]:
    if not isinstance(spec, dict):
        raise RecipeLoadError("A receita precisa ser um objeto JSON.")
    if spec.get("status") != "frozen":
        raise RecipeLoadError("Só receita congelada (status frozen) pode ser carregada.")
    name = spec.get("name")
    if not isinstance(name, str) or not name.strip():
        raise RecipeLoadError("A receita precisa de um name não vazio.")
    return name, _max_script_chars(spec)


def load_frozen_recipe(session: Session, spec: Any) -> RenderRecipe:
    """Grava a receita congelada e a torna a única vigente, numa transação só."""
    name, max_script_chars = _validated(spec)
    recipe = session.scalar(select(RenderRecipe).where(RenderRecipe.name == name))
    if recipe is not None and recipe.spec != spec:
        raise RecipeLoadError(
            f"Já existe a receita {name} com conteúdo diferente; receita gravada nunca muda."
        )
    # A vigente anterior sai antes de a nova entrar, por causa do índice único parcial.
    session.execute(
        update(RenderRecipe)
        .where(RenderRecipe.is_current, RenderRecipe.name != name)
        .values(is_current=False)
    )
    if recipe is None:
        recipe = RenderRecipe(name=name, max_script_chars=max_script_chars, spec=spec)
        session.add(recipe)
    recipe.is_current = True
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise RecipeLoadError(
            f"A receita {name} foi alterada por outra carga; tente de novo."
        ) from exc
    return recipe


def panel_calibration_recipe(
    session: Session, settings: Settings, user_id: UUID, *, lock: bool = False
) -> RenderRecipe | None:
    if not settings.dev_calibration_enabled:
        return None
    query = (
        select(RenderRecipe)
        .where(
            ~RenderRecipe.is_current,
            RenderRecipe.spec["dev_calibration_user_id"].as_string() == str(user_id),
        )
        .order_by(RenderRecipe.created_at.desc(), RenderRecipe.id.desc())
        .limit(1)
    )
    if lock:
        query = query.with_for_update()
    recipe = session.scalar(query)
    if recipe is not None and session.scalar(
        select(VideoJob.id).where(VideoJob.recipe_id == recipe.id).limit(1)
    ) is None:
        return recipe
    return None


def register_dev_calibration_recipe(
    session: Session, settings: Settings, username: str, spec: Any
) -> RenderRecipe:
    if not settings.dev_calibration_enabled:
        raise RecipeLoadError("Calibração de ponta a ponta desabilitada neste ambiente.")
    if not isinstance(spec, dict) or spec.get("status") != "draft":
        raise RecipeLoadError("A calibração exige uma receita draft.")
    name = spec.get("name")
    if not isinstance(name, str) or not name.strip():
        raise RecipeLoadError("A receita precisa de um name não vazio.")
    user = session.scalar(select(User).where(User.username == username, User.disabled_at.is_(None)))
    if user is None:
        raise RecipeLoadError("Usuário do painel não localizado ou desabilitado.")
    recipe = RenderRecipe(
        name=name,
        max_script_chars=_max_script_chars(spec),
        spec={**spec, "dev_calibration_user_id": str(user.id)},
        is_current=False,
    )
    session.add(recipe)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise RecipeLoadError(f"Já existe uma receita com o nome {name}.") from exc
    return recipe
