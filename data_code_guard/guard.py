import datetime as dt

import pandas as pd

from zoneinfo import ZoneInfo

from .fabric_runner import FabricRunner


class CodeGuard:
    """
    Public interface for Data CodeGuard.

    Modes
    -----
    CHECK:
        Scan notebooks and report formatting/validation findings.
        No notebooks are modified.

    FIX_SAFE:
        Apply safe deterministic formatting changes.
        Backup should be created before notebook modification.
    """

    VALID_MODES = {"CHECK", "FIX_SAFE"}

    def __init__(
        self,
        mode="CHECK",
        workspace_filters=None,
        notebook_filters=None,
        backup_dir="Files/notebook_format_backup",
        line_length=100,
        use_isort=True,
        max_cell_lines=150,
    ):
        # Normalize mode
        mode = str(mode).upper()

        if mode not in self.VALID_MODES:
            raise ValueError(
                f"Unsupported mode: {mode}. "
                f"Supported modes: {sorted(self.VALID_MODES)}"
            )

        if line_length <= 0:
            raise ValueError("line_length must be greater than 0.")

        if max_cell_lines <= 0:
            raise ValueError(
                "max_cell_lines must be greater than 0."
            )

        self.mode = mode
        self.workspace_filters = list(
            workspace_filters or []
        )
        self.notebook_filters = list(
            notebook_filters or []
        )

        self.backup_dir = backup_dir
        self.line_length = line_length
        self.use_isort = use_isort
        self.max_cell_lines = max_cell_lines

        # Unique identifier for this execution
        # self.run_id = dt.datetime.now().strftime(
        #     "%Y%m%d_%H%M%S"
        # )
        self.run_id = dt.datetime.now(
                ZoneInfo("Asia/Kolkata")
                ).strftime("%Y%m%d_%H%M%S")
        # Fabric-specific implementation
        self.runner = FabricRunner(
            workspace_filters=self.workspace_filters,
            notebook_filters=self.notebook_filters,
            backup_dir=self.backup_dir,
        )

    def scan(self) -> pd.DataFrame:
        """
        Scan Fabric notebooks.

        CHECK:
            Report only.

        FIX_SAFE:
            Allow FabricRunner to backup and apply
            safe deterministic changes.
        """

        results = self.runner.scan(
            mode=self.mode,
            run_id=self.run_id,
            line_length=self.line_length,
            use_isort=self.use_isort,
            max_cell_lines=self.max_cell_lines,
        )

        if results is None:
            results = []

        return pd.DataFrame(results)