"""Comando `avatar-api` de administração da instalação."""

import argparse
import getpass
import hashlib
import json
import sys

from sqlalchemy.orm import Session

from avatar_api.auth import UserCreationError, create_user, set_password
from avatar_api.config import Settings
from avatar_api.db import create_db_engine
from avatar_api.devseed import seed_dev_catalog
from avatar_api.recipes import RecipeLoadError, load_frozen_recipe, register_dev_calibration_recipe


def _read_password(from_stdin: bool) -> str | None:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    password = getpass.getpass("Senha: ")
    if getpass.getpass("Confirme a senha: ") != password:
        return None
    return password


def _users_create(args: argparse.Namespace) -> int:
    database_url = Settings.from_env().database_url
    if not database_url:
        print("Erro: defina DATABASE_URL para acessar o banco.", file=sys.stderr)
        return 1
    password = _read_password(args.password_stdin)
    if password is None:
        print("Erro: as senhas digitadas não conferem.", file=sys.stderr)
        return 1
    engine = create_db_engine(database_url)
    try:
        with Session(engine, expire_on_commit=False) as db:
            user = create_user(db, args.username, password)
    except UserCreationError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Usuário {user.username} criado.")
    return 0


def _users_set_password(args: argparse.Namespace) -> int:
    database_url = Settings.from_env().database_url
    if not database_url:
        print("Erro: defina DATABASE_URL para acessar o banco.", file=sys.stderr)
        return 1
    password = _read_password(args.password_stdin)
    if password is None:
        print("Erro: as senhas digitadas não conferem.", file=sys.stderr)
        return 1
    engine = create_db_engine(database_url)
    try:
        with Session(engine, expire_on_commit=False) as db:
            user = set_password(db, args.username, password)
    except UserCreationError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Senha de {user.username} redefinida.")
    return 0


def _recipes_load(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    if not settings.database_url:
        print("Erro: defina DATABASE_URL para acessar o banco.", file=sys.stderr)
        return 1
    try:
        spec = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        print(f"Erro: a entrada padrão não é um JSON válido ({exc}).", file=sys.stderr)
        return 1
    engine = create_db_engine(settings.database_url)
    try:
        with Session(engine, expire_on_commit=False) as db:
            if args.calibration_user:
                recipe = register_dev_calibration_recipe(db, settings, args.calibration_user, spec)
            else:
                recipe = load_frozen_recipe(db, spec)
    except RecipeLoadError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"{recipe.id} {recipe.name}")
    if args.calibration_user:
        spec_bytes = json.dumps(recipe.spec, sort_keys=True, separators=(",", ":")).encode()
        print(f"SHA-256: {hashlib.sha256(spec_bytes).hexdigest()}")
    return 0


def _seed_dev(args: argparse.Namespace) -> int:
    settings = Settings.from_env()
    if settings.app_env != "development":
        print("Erro: seed-dev só roda com APP_ENV=development.", file=sys.stderr)
        return 1
    if not settings.database_url:
        print("Erro: defina DATABASE_URL para acessar o banco.", file=sys.stderr)
        return 1
    engine = create_db_engine(settings.database_url)
    try:
        with Session(engine, expire_on_commit=False) as db:
            catalog = seed_dev_catalog(db, settings.data_dir)
    finally:
        engine.dispose()
    print(json.dumps(catalog.as_json()))
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="avatar-api", description="Administração da API.")
    commands = parser.add_subparsers(dest="command", required=True)
    users = commands.add_parser("users", help="Usuários do painel.")
    users_commands = users.add_subparsers(dest="users_command", required=True)
    create = users_commands.add_parser("create", help="Cria um usuário do painel.")
    create.add_argument("--username", required=True, help="Nome de usuário.")
    create.add_argument(
        "--password-stdin",
        action="store_true",
        help="Lê a senha da primeira linha da entrada padrão em vez de perguntar.",
    )
    create.set_defaults(handler=_users_create)
    reset = users_commands.add_parser(
        "set-password",
        help="Troca a senha de um usuário, reativa o acesso e encerra as sessões dele.",
    )
    reset.add_argument("--username", required=True, help="Nome de usuário.")
    reset.add_argument(
        "--password-stdin",
        action="store_true",
        help="Lê a senha da primeira linha da entrada padrão em vez de perguntar.",
    )
    reset.set_defaults(handler=_users_set_password)
    recipes = commands.add_parser("recipes", help="Receitas de renderização.")
    recipes_commands = recipes.add_subparsers(dest="recipes_command", required=True)
    load = recipes_commands.add_parser(
        "load", help="Registra como vigente a receita congelada lida da entrada padrão."
    )
    load.set_defaults(handler=_recipes_load, calibration_user=None)
    calibration = recipes_commands.add_parser(
        "calibrate-dev", help="Registra um rascunho para um único teste no painel DEV."
    )
    calibration.add_argument("--user", required=True, dest="calibration_user")
    calibration.set_defaults(handler=_recipes_load)
    seed = commands.add_parser(
        "seed-dev", help="Cria receita, avatar e cenário de desenvolvimento (APP_ENV=development)."
    )
    seed.set_defaults(handler=_seed_dev)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    sys.exit(main())
