"""Only this isolated environment imports Sierra's SDK and simulation dependencies."""
from pathlib import Path
import tomllib
from ..backends.material import write
from ..backends.worker import main
from .agent import FruitFlyTau2Agent
from .configuration import VERSION
from .messages import declarations
from .results import outcome


def tasks(payload):
    import tau2
    from tau2.registry import registry
    from tau2.utils.utils import DATA_DIR
    source = Path(payload['settings']['source']).resolve()
    version = tomllib.loads((source / 'pyproject.toml').read_text())['project']['version']
    # The release tag already contains the next development metadata.
    if version != '0.2.1-dev' or Path(tau2.__file__).resolve().parent != source / 'src/tau2':
        raise ValueError('expected the pinned v0.2.0 checkout')
    if Path(DATA_DIR).resolve() != source / 'data':
        raise ValueError('wrong simulation data directory')
    return registry.get_tasks_loader(payload['selection'])()


def probe(payload):
    rows = [{'id': str(task.id)} for task in tasks(payload)]
    result = {'version': VERSION, 'tasks': rows}
    if payload['full']:
        from tau2.registry import registry
        from tau2.orchestrator.orchestrator import Orchestrator
        from tau2.evaluator.evaluator import evaluate_simulation
        from tau2.user.user_simulator import UserSimulator
        env = registry.get_env_constructor(payload['selection'])()
        if not all(map(callable, (Orchestrator.run, evaluate_simulation, UserSimulator))):
            raise ValueError('incompatible official environment')
        result.update(tools=declarations(env), policy=env.get_policy())
    return result


def execute(payload, client, root):
    from tau2.registry import registry
    from tau2.orchestrator.orchestrator import Orchestrator
    from tau2.evaluator.evaluator import EvaluationType, evaluate_simulation
    from tau2.user.user_simulator import UserSimulator
    domain = payload['selection']
    config = payload['settings']['simulation']
    task, = [t for t in tasks(payload) if str(t.id) == payload['task_id']]
    env = registry.get_env_constructor(domain)()
    tools = env.get_user_tools() if env.user_tools else None
    user = UserSimulator(tools=tools, instructions=str(task.user_scenario), llm=config['user_model'], llm_args={})
    orchestrator = Orchestrator(domain=domain, agent=FruitFlyTau2Agent(client, env), user=user,
        environment=env, task=task, max_steps=config['max_steps'], max_errors=config['max_errors'],
        seed=(config['seed'] + payload['attempt'] - 1) % 2**32, solo_mode=False)
    simulation = orchestrator.run()
    client.close()
    write(root / 'official/simulation.json', simulation.model_dump(mode='json', exclude={
        'messages': {'__all__': {'raw_data'}}}))
    reward = evaluate_simulation(domain=domain, task=task, simulation=simulation,
                                 evaluation_type=EvaluationType.ALL, solo_mode=False)
    write(root / 'official/evaluation.json', reward.model_dump(mode='json'))
    return outcome(simulation, reward)


if __name__ == '__main__':
    main(probe, execute)
