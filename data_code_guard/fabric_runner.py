import json
import re
import time
from copy import deepcopy

from .python_formatter import format_python
from .sql_formatter import format_sql
from .validators import validate_cell


class FabricRunner:
    """
    Microsoft Fabric notebook discovery, scanning,
    backup, formatting, update and verification.
    """

    VALID_MODES = {
        "CHECK",
        "FIX_SAFE",
    }

    def __init__(
        self,
        workspace_filters=None,
        notebook_filters=None,
        backup_dir=None,
    ):
        self.workspace_filters = list(
            workspace_filters or []
        )

        self.notebook_filters = list(
            notebook_filters or []
        )

        self.backup_dir = backup_dir

    # -------------------------------------------------------------
    # Fabric runtime libraries
    # -------------------------------------------------------------

    @staticmethod
    def _fabric():
        """
        Import sempy.fabric only when running inside Fabric.
        """

        try:
            import sempy.fabric as fabric

            return fabric

        except ImportError as error:
            raise RuntimeError(
                "sempy is unavailable. "
                "FabricRunner must run inside a "
                "Microsoft Fabric notebook."
            ) from error

    @staticmethod
    def _labs():
        """
        Import Semantic Link Labs only when required.
        """

        try:
            import sempy_labs as labs

            return labs

        except ImportError as error:
            raise RuntimeError(
                "semantic-link-labs is not installed. "
                "Install it in the Fabric environment."
            ) from error

    @staticmethod
    def _notebookutils():
        """
        Import notebookutils only inside Fabric.
        """

        try:
            import notebookutils

            return notebookutils

        except ImportError as error:
            raise RuntimeError(
                "notebookutils is unavailable. "
                "FabricRunner must run inside a "
                "Microsoft Fabric notebook."
            ) from error

    def _current_workspace_name(self):
        return self._notebookutils().runtime.context.get(
            "currentWorkspaceName"
        )

    def _current_notebook_name(self):
        return self._notebookutils().runtime.context.get(
            "currentNotebookName"
        )

    # -------------------------------------------------------------
    # General utilities
    # -------------------------------------------------------------

    @staticmethod
    def _safe_name(value):
        """
        Convert a workspace or notebook name into a
        safe backup path component.
        """

        return re.sub(
            r"[^\w.-]+",
            "_",
            str(value),
        )

    def _matches_notebook_filter(
        self,
        notebook_name,
    ):
        """
        Empty notebook_filters means all notebooks.

        Each filter is treated as a case-insensitive
        regular expression.
        """

        if not self.notebook_filters:
            return True

        return any(
            re.search(
                pattern,
                notebook_name,
                flags=re.IGNORECASE,
            )
            for pattern in self.notebook_filters
        )

    @staticmethod
    def _retry(
        function,
        *args,
        retries=3,
        **kwargs,
    ):
        """
        Retry Fabric API calls using exponential backoff.
        """

        for attempt in range(
            1,
            retries + 1,
        ):
            try:
                return function(
                    *args,
                    **kwargs,
                )

            except Exception:
                if attempt == retries:
                    raise

                time.sleep(2 ** attempt)

    # -------------------------------------------------------------
    # Language detection
    # -------------------------------------------------------------

    @staticmethod
    def _normalize_language(
        language_name,
    ):
        """
        Convert Fabric language names into CodeGuard languages.
        """

        value = (
            str(language_name or "")
            .strip()
            .lower()
            .replace("_", "")
            .replace("-", "")
            .replace(" ", "")
        )

        if value in {
            "python",
            "pyspark",
            "synapsepyspark",
            "py",
        }:
            return "python"

        if value in {
            "sql",
            "sparksql",
        }:
            return "sparksql"

        if value in {
            "tsql",
            "sqldatawarehouse",
            "datawarehouse",
            "warehouse",
        }:
            return "tsql"

        return "other"

    @staticmethod
    def _metadata_language_group(
        metadata,
    ):
        """
        Get Fabric's language-group value from metadata.

        Fabric metadata may use different key styles.
        """

        microsoft_metadata = (
            metadata.get("microsoft") or {}
        )

        language_group = (
            microsoft_metadata.get("language_group")
            or microsoft_metadata.get("languageGroup")
            or metadata.get("language_group")
            or metadata.get("languageGroup")
            or ""
        )

        return (
            str(language_group)
            .strip()
            .lower()
            .replace("_", "")
            .replace("-", "")
            .replace(" ", "")
        )

    def _default_notebook_language(
        self,
        notebook,
    ):
        """
        Get the notebook's default language from Fabric metadata.
        """

        metadata = (
            notebook.get("metadata", {})
            or {}
        )

        language_group = (
            self._metadata_language_group(
                metadata
            )
        )

        if language_group in {
            "sqldatawarehouse",
            "datawarehouse",
            "warehouse",
            "tsql",
        }:
            return "tsql"

        kernel_name = (
            metadata.get("kernel_info")
            or {}
        ).get("name")

        if (
            self._normalize_language(
                kernel_name
            )
            == "tsql"
        ):
            return "tsql"

        candidates = [
            (
                metadata.get("language_info")
                or {}
            ).get("name"),
            (
                metadata.get("microsoft")
                or {}
            ).get("language"),
            kernel_name,
        ]

        for candidate in candidates:
            if not candidate:
                continue

            language = (
                self._normalize_language(
                    candidate
                )
            )

            if language != "other":
                return language

        # Fabric notebooks commonly default to Python.
        return "python"

    def _classify_cell(
        self,
        source,
        cell,
        default_language,
    ):
        """
        Determine the effective language of a Fabric cell.

        Priority:
            1. Cell magic command
            2. Cell language metadata
            3. Notebook default language

        Returns
        -------
        language, header, body

        Header contains any leading blank lines and the
        cell-magic line. Body contains the code to format.
        """

        if not source:
            return (
                default_language,
                "",
                source,
            )

        lines = source.splitlines()

        first_code_line_index = None

        for index, line in enumerate(lines):
            if line.strip():
                first_code_line_index = index
                break

        # -----------------------------------------------------
        # 1. Magic command has highest priority
        # -----------------------------------------------------

        if first_code_line_index is not None:
            first_line = lines[
                first_code_line_index
            ].strip()

            if first_line.startswith("%%"):
                magic = (
                    first_line
                    .split()[0][2:]
                    .strip()
                    .lower()
                )

                magic_languages = {
                    "python": "python",
                    "pyspark": "python",
                    "sql": "sparksql",
                    "sparksql": "sparksql",
                    "tsql": "tsql",
                }

                language = (
                    magic_languages.get(
                        magic,
                        "other",
                    )
                )

                header = "\n".join(
                    lines[
                        : first_code_line_index + 1
                    ]
                )

                body = "\n".join(
                    lines[
                        first_code_line_index + 1:
                    ]
                )

                return (
                    language,
                    header,
                    body,
                )

        # -----------------------------------------------------
        # 2. Cell-level Fabric metadata
        # -----------------------------------------------------

        cell_metadata = (
            cell.get("metadata", {})
            or {}
        )

        microsoft_metadata = (
            cell_metadata.get("microsoft")
            or {}
        )

        cell_language = (
            microsoft_metadata.get("language")
            or cell_metadata.get("language")
        )

        language_group = (
            self._metadata_language_group(
                cell_metadata
            )
        )

        if cell_language:
            language = (
                self._normalize_language(
                    cell_language
                )
            )

            # A Fabric Warehouse/T-SQL cell may report
            # language="sql" and language_group="sqldatawarehouse".
            if (
                language == "sparksql"
                and language_group
                in {
                    "sqldatawarehouse",
                    "datawarehouse",
                    "warehouse",
                    "tsql",
                }
            ):
                language = "tsql"

            return (
                language,
                "",
                source,
            )

        if language_group in {
            "sqldatawarehouse",
            "datawarehouse",
            "warehouse",
            "tsql",
        }:
            return (
                "tsql",
                "",
                source,
            )

        # -----------------------------------------------------
        # 3. Notebook default language
        # -----------------------------------------------------

        return (
            default_language,
            "",
            source,
        )

    # -------------------------------------------------------------
    # Workspace and notebook discovery
    # -------------------------------------------------------------

    def target_workspaces(self):
        """
        Resolve the target Fabric workspace names.

        No filter:
            Current workspace.

        ["ALL"]:
            Every visible workspace.

        Otherwise:
            Exact workspace names provided by the user.
        """

        if not self.workspace_filters:
            return [
                self._current_workspace_name()
            ]

        if any(
            str(value).upper() == "ALL"
            for value in self.workspace_filters
        ):
            workspaces = (
                self._fabric()
                .list_workspaces()
            )

            return list(
                workspaces["Name"]
            )

        return self.workspace_filters

    def list_notebooks(
        self,
        workspace_name,
    ):
        """
        List Fabric notebooks within one workspace.
        """

        items = (
            self._fabric()
            .list_items(
                type="Notebook",
                workspace=workspace_name,
            )
        )

        if (
            items is None
            or items.empty
        ):
            return []

        notebooks = []

        for notebook_name in items[
            "Display Name"
        ].tolist():
            if not self._matches_notebook_filter(
                notebook_name
            ):
                continue

            notebooks.append(
                {
                    "workspace": workspace_name,
                    "name": notebook_name,
                }
            )

        return notebooks

    # -------------------------------------------------------------
    # Notebook read and update
    # -------------------------------------------------------------

    def read_notebook(
        self,
        notebook,
    ):
        """
        Read a Fabric notebook definition as IPYNB JSON text.
        """

        notebook_name = notebook["name"]
        workspace_name = notebook["workspace"]

        try:
            raw_definition = (
                self._labs()
                .get_notebook_definition(
                    notebook_name,
                    workspace=workspace_name,
                    format="ipynb",
                )
            )

        except TypeError:
            # Compatibility with earlier
            # semantic-link-labs versions.
            raw_definition = (
                self._labs()
                .get_notebook_definition(
                    notebook_name,
                    workspace=workspace_name,
                )
            )

        if isinstance(
            raw_definition,
            bytes,
        ):
            return raw_definition.decode(
                "utf-8"
            )

        return raw_definition

    def update_notebook(
        self,
        notebook,
        definition,
    ):
        """
        Update a Fabric notebook definition.
        """

        notebook_name = notebook["name"]
        workspace_name = notebook["workspace"]

        try:
            (
                self._labs()
                .update_notebook_definition(
                    notebook_name,
                    notebook_content=definition,
                    workspace=workspace_name,
                    format="ipynb",
                )
            )

        except TypeError:
            (
                self._labs()
                .update_notebook_definition(
                    notebook_name,
                    notebook_content=definition,
                    workspace=workspace_name,
                )
            )

    # -------------------------------------------------------------
    # Backup
    # -------------------------------------------------------------

    def backup_notebook(
        self,
        workspace_name,
        notebook_name,
        raw_definition,
        run_id,
    ):
        """
        Back up the original IPYNB before updating it.

        The backup folder is created only when a notebook
        actually requires an update.
        """

        if not self.backup_dir:
            return None

        notebookutils = (
            self._notebookutils()
        )

        safe_workspace = (
            self._safe_name(
                workspace_name
            )
        )

        safe_notebook = (
            self._safe_name(
                notebook_name
            )
        )

        backup_folder = (
            f"{self.backup_dir}/"
            f"{run_id}/"
            f"{safe_workspace}"
        )

        notebookutils.fs.mkdirs(
            backup_folder
        )

        backup_path = (
            f"{backup_folder}/"
            f"{safe_notebook}.ipynb"
        )

        notebookutils.fs.put(
            backup_path,
            raw_definition,
            True,
        )

        return backup_path

    # -------------------------------------------------------------
    # Cell formatting
    # -------------------------------------------------------------

    def _format_tsql_with_safe_fallback(
        self,
        body,
    ):
        """
        Format a cell identified by Fabric as T-SQL.

        First try the SQLFluff T-SQL dialect.

        If T-SQL parsing fails, try Spark SQL. This supports
        cells whose Fabric metadata says T-SQL but whose code
        contains Spark SQL syntax such as:

            CREATE OR REPLACE TABLE ... AS SELECT ...

        If neither dialect works, preserve the original cell
        and raise the original T-SQL error.
        """

        try:
            formatted_body, changed = (
                format_sql(
                    source=body,
                    dialect="tsql",
                )
            )

            return (
                formatted_body,
                changed,
                "tsql",
                "",
            )

        except RuntimeError as tsql_error:
            try:
                formatted_body, changed = (
                    format_sql(
                        source=body,
                        dialect="sparksql",
                    )
                )

                return (
                    formatted_body,
                    changed,
                    "sparksql",
                    (
                        "Fabric classified the cell as T-SQL, "
                        "but the SQL was formatted using the "
                        "Spark SQL dialect."
                    ),
                )

            except Exception:
                # Preserve and show the original T-SQL error.
                raise tsql_error

    def _process_cell(
        self,
        source,
        cell,
        default_language,
        line_length,
        use_isort,
    ):
        """
        Format one notebook cell.

        Returns
        -------
        language,
        formatted source,
        changed,
        status
        """

        (
            language,
            header,
            body,
        ) = self._classify_cell(
            source,
            cell,
            default_language,
        )

        status_note = ""

        # -----------------------------------------------------
        # Python / PySpark
        # -----------------------------------------------------

        if language == "python":
            formatted_body, _ = (
                format_python(
                    source=body,
                    line_length=line_length,
                    use_isort=use_isort,
                    sql_dialect="sparksql",
                )
            )

        # -----------------------------------------------------
        # Spark SQL
        # -----------------------------------------------------

        elif language == "sparksql":
            formatted_body, _ = (
                format_sql(
                    source=body,
                    dialect="sparksql",
                )
            )

        # -----------------------------------------------------
        # T-SQL with controlled Spark SQL fallback
        # -----------------------------------------------------

        elif language == "tsql":
            (
                formatted_body,
                _,
                effective_dialect,
                fallback_note,
            ) = (
                self._format_tsql_with_safe_fallback(
                    body
                )
            )

            if effective_dialect == "sparksql":
                status_note = (
                    " [T-SQL metadata; "
                    "formatted as Spark SQL]"
                )

                if fallback_note:
                    status_note = (
                        f"{status_note} "
                        f"{fallback_note}"
                    )

        # -----------------------------------------------------
        # Unsupported language
        # -----------------------------------------------------

        else:
            return (
                language,
                source,
                False,
                (
                    "skipped: language "
                    f"'{language}' is not supported"
                ),
            )

        # Restore the magic-command header.
        if header:
            formatted_source = (
                f"{header}\n"
                f"{formatted_body}"
            )
        else:
            formatted_source = (
                formatted_body
            )

        changed = (
            formatted_source != source
        )

        status = (
            "formatted"
            if changed
            else "unchanged"
        )

        if status_note:
            status += status_note

        return (
            language,
            formatted_source,
            changed,
            status,
        )

    def process_notebook(
        self,
        notebook_definition,
        line_length,
        use_isort,
        max_cell_lines,
    ):
        """
        Process all code cells in one notebook.

        The supplied notebook definition is modified in memory.
        """

        default_language = (
            self._default_notebook_language(
                notebook_definition
            )
        )

        rows = []
        changed_count = 0

        for index, cell in enumerate(
            notebook_definition.get(
                "cells",
                [],
            )
        ):
            if (
                cell.get("cell_type")
                != "code"
            ):
                continue

            source = "".join(
                cell.get(
                    "source",
                    [],
                )
            )

            if not source.strip():
                continue

            # Detect the language before formatting.
            # This ensures the report still shows the correct
            # language if formatting fails.
            (
                language,
                _,
                _,
            ) = self._classify_cell(
                source,
                cell,
                default_language,
            )

            status = "unchanged"

            try:
                (
                    language,
                    new_source,
                    changed,
                    status,
                ) = self._process_cell(
                    source=source,
                    cell=cell,
                    default_language=(
                        default_language
                    ),
                    line_length=(
                        line_length
                    ),
                    use_isort=(
                        use_isort
                    ),
                )

                if changed:
                    cell["source"] = (
                        new_source.splitlines(
                            keepends=True
                        )
                    )

                    changed_count += 1

            except Exception as error:
                status = (
                    "skipped: "
                    f"{type(error).__name__}: "
                    f"{error}"
                )

            findings = validate_cell(
                source=source,
                max_cell_lines=(
                    max_cell_lines
                ),
            )

            rows.append(
                {
                    "cell": f"cell {index}",
                    "language": language,
                    "status": status,
                    "flags": "; ".join(
                        finding.get(
                            "message",
                            str(finding),
                        )
                        for finding in findings
                    ),
                }
            )

        return (
            changed_count,
            rows,
            default_language,
        )

    # -------------------------------------------------------------
    # Verification
    # -------------------------------------------------------------

    @staticmethod
    def _cell_sources(
        notebook_definition,
    ):
        """
        Return normalized cell source text for verification.
        """

        return [
            "".join(
                cell.get(
                    "source",
                    [],
                )
            )
            for cell in notebook_definition.get(
                "cells",
                [],
            )
        ]

    def verify_notebook(
        self,
        notebook,
        expected_definition,
    ):
        """
        Re-read the notebook after update and compare
        the cell source values.
        """

        actual_raw = self._retry(
            self.read_notebook,
            notebook,
        )

        actual_definition = (
            json.loads(
                actual_raw
            )
        )

        actual_sources = (
            self._cell_sources(
                actual_definition
            )
        )

        expected_sources = (
            self._cell_sources(
                expected_definition
            )
        )

        return (
            actual_sources
            == expected_sources
        )

    # -------------------------------------------------------------
    # Main public scan method
    # -------------------------------------------------------------

    def scan(
        self,
        mode,
        run_id,
        line_length=100,
        use_isort=False,
        max_cell_lines=150,
    ):
        """
        CHECK:
            Scan and report only.

        FIX_SAFE:
            Back up, format, update and verify notebooks.
        """

        mode = str(mode).upper()

        if mode not in self.VALID_MODES:
            raise ValueError(
                f"Unsupported mode: {mode}. "
                f"Supported modes: "
                f"{sorted(self.VALID_MODES)}"
            )

        report = []

        current_notebook = (
            self._current_notebook_name()
        )

        current_workspace = (
            self._current_workspace_name()
        )

        for workspace_name in (
            self.target_workspaces()
        ):
            try:
                notebooks = (
                    self.list_notebooks(
                        workspace_name
                    )
                )

            except Exception as error:
                report.append(
                    {
                        "workspace": workspace_name,
                        "notebook": "-",
                        "cell": "WORKSPACE",
                        "language": "-",
                        "status": (
                            "workspace FAILED: "
                            f"{type(error).__name__}: "
                            f"{error}"
                        ),
                        "flags": "",
                        "backup_path": "",
                    }
                )

                continue

            for notebook in notebooks:
                notebook_name = (
                    notebook["name"]
                )

                # Do not process the notebook currently
                # executing CodeGuard.
                if (
                    notebook_name
                    == current_notebook
                    and workspace_name
                    == current_workspace
                ):
                    report.append(
                        {
                            "workspace": (
                                workspace_name
                            ),
                            "notebook": (
                                notebook_name
                            ),
                            "cell": "NOTEBOOK",
                            "language": "-",
                            "status": (
                                "skipped: current "
                                "executing notebook"
                            ),
                            "flags": "",
                            "backup_path": "",
                        }
                    )

                    continue

                try:
                    raw_definition = (
                        self._retry(
                            self.read_notebook,
                            notebook,
                        )
                    )

                    original_definition = (
                        json.loads(
                            raw_definition
                        )
                    )

                    formatted_definition = (
                        deepcopy(
                            original_definition
                        )
                    )

                    (
                        changed_count,
                        cell_rows,
                        default_language,
                    ) = self.process_notebook(
                        notebook_definition=(
                            formatted_definition
                        ),
                        line_length=(
                            line_length
                        ),
                        use_isort=(
                            use_isort
                        ),
                        max_cell_lines=(
                            max_cell_lines
                        ),
                    )

                    for row in cell_rows:
                        report.append(
                            {
                                "workspace": (
                                    workspace_name
                                ),
                                "notebook": (
                                    notebook_name
                                ),
                                "cell": (
                                    row["cell"]
                                ),
                                "language": (
                                    row["language"]
                                ),
                                "status": (
                                    row["status"]
                                ),
                                "flags": (
                                    row["flags"]
                                ),
                                "backup_path": "",
                            }
                        )

                    backup_path = ""

                    if changed_count == 0:
                        outcome = (
                            "no changes required"
                        )

                    elif mode == "CHECK":
                        outcome = (
                            f"{changed_count} "
                            "cell(s) would change; "
                            "CHECK mode made no updates"
                        )

                    else:
                        backup_path = (
                            self.backup_notebook(
                                workspace_name=(
                                    workspace_name
                                ),
                                notebook_name=(
                                    notebook_name
                                ),
                                raw_definition=(
                                    raw_definition
                                ),
                                run_id=run_id,
                            )
                        )

                        if not backup_path:
                            raise RuntimeError(
                                "Notebook was not updated "
                                "because the backup could "
                                "not be created."
                            )

                        updated_content = (
                            json.dumps(
                                formatted_definition,
                                indent=1,
                                ensure_ascii=False,
                            )
                        )

                        self._retry(
                            self.update_notebook,
                            notebook,
                            updated_content,
                        )

                        verified = (
                            self.verify_notebook(
                                notebook=notebook,
                                expected_definition=(
                                    formatted_definition
                                ),
                            )
                        )

                        if verified:
                            outcome = (
                                f"updated "
                                f"{changed_count} "
                                "cell(s) and verified"
                            )
                        else:
                            outcome = (
                                "VERIFY MISMATCH: "
                                "review the backup"
                            )

                    report.append(
                        {
                            "workspace": (
                                workspace_name
                            ),
                            "notebook": (
                                notebook_name
                            ),
                            "cell": "NOTEBOOK",
                            "language": (
                                default_language
                            ),
                            "status": outcome,
                            "flags": "",
                            "backup_path": (
                                backup_path or ""
                            ),
                        }
                    )

                except Exception as error:
                    report.append(
                        {
                            "workspace": (
                                workspace_name
                            ),
                            "notebook": (
                                notebook_name
                            ),
                            "cell": "NOTEBOOK",
                            "language": "-",
                            "status": (
                                "FAILED: "
                                f"{type(error).__name__}: "
                                f"{error}"
                            ),
                            "flags": "",
                            "backup_path": "",
                        }
                    )

                # Reduce Fabric API throttling.
                time.sleep(1)

        return report