from importlib.resources import files


def get_sqlfluff_config_path() -> str:
    """
    Return the SQLFluff configuration bundled
    inside the data_code_guard package.
    """

    config_file = (
        files("data_code_guard")
        .joinpath("config")
        .joinpath("sqlfluff.cfg")
    )

    return str(config_file)