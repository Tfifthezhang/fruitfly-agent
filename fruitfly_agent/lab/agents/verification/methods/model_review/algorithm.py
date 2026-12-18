"""Optional advisory review with a single independent, tool-free invocation."""
import asyncio
import json
from fruitfly_agent.lab.context_manager.measurement import new_measurement_scope
from fruitfly_agent.core.config import AgentLoopConfig
from fruitfly_agent.core.data_model import UserMessage, ImageBlock, TextBlock
from fruitfly_agent.core.loop import run_agent_loop


async def review(context, settings, materials, signal):
    images = materials.get('images', ())
    if any(not isinstance(block.get("data"), str) for _, block in images):
        return dict(status="unavailable", reason="review requires authorized inline images")
    size = sum(len(block['data'].encode()) for _, block in images)
    if size > settings['review_image_bytes']:
        return dict(status='unavailable', reason='image budget exceeded')
    text = json.dumps({k: v for k, v in materials.items() if k != 'images'}, ensure_ascii=False)
    content = [TextBlock(text)]
    for source, block in images:
        content.extend([TextBlock('Image source ' + source), ImageBlock.from_dict(block)])
    if not materials['results'] or len(text.encode()) > settings['review_bytes']:
        return dict(status='unavailable', reason='missing or oversized text evidence')
    binding = context.provider_for_role('task_reviewer', settings['review_tokens'])
    if images and getattr(binding.provider, "vision", None) is False:
        return dict(status="unavailable", reason="review model cannot receive images")
    config = AgentLoopConfig(context_meter=new_measurement_scope(None), provider=binding.provider, model=binding.model,
        system_prompt=settings['quality_prompt'], max_turns=1, max_tool_calls_per_turn=0,
        max_tokens=min(settings['review_tokens'], binding.max_output_tokens or settings['review_tokens']),
        context_window=binding.context_window or 200000)
    try:
        async with asyncio.timeout(settings['review_seconds']):
            result = await run_agent_loop(config, [UserMessage(content if images else text)], signal=signal)
        if result.stop_reason == 'stop' and result.messages[-1].role == 'assistant':
            answer = result.messages[-1]
            if answer.text.strip() and not answer.tool_calls:
                return dict(status='advisory', model=binding.model, findings=answer.text[:4000],
                            sources=list(materials['results']), image_count=len(images))
    except TimeoutError:
        return dict(status='unavailable', reason='review timed out')
    return dict(status='unavailable', reason='no complete review')
