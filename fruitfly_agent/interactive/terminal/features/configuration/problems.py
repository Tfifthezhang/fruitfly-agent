"""Display operation blockers and return the selected repair target."""

from fruitfly_agent.interactive.contracts.configuration import ConfigurationProblem

from .forms import FormIO


def show_problems(
    form: FormIO, problems: tuple[ConfigurationProblem, ...], warnings: tuple[str, ...]
) -> ConfigurationProblem | None:
    entries = {index: problem for index, problem in enumerate(problems, start=1)}
    labels = {index: f"{problem.profile} · {problem.message}" for index, problem in entries.items()}
    labels[0] = "Back"
    details = {index: f"Source: {problem.source}\nBlocks: {', '.join(problem.operations)}"
               for index, problem in entries.items()}
    described = {problem.message for problem in problems}
    _, choice = form.choose_value(
        title="Configuration issues",
        subtitle="\n".join(message for message in warnings if message not in described),
        values=(*entries, 0),
        current=0,
        labels=labels,
        details=details,
    )
    return entries.get(choice)
