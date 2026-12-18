// simulation-with-ngspice v1.11.2 的公开网表主题。先确认扩展已注册，响应内容留在编辑器。
const bus = eda.sys_MessageBus;
try {
  await bus.rpcCallPublic('jlc-ngspice-waveform:request-netlist', undefined, 2000);
} catch (error) {
  throw new Error('嘉立创 NGspice 扩展未响应，请确认已启用官方扩展并打开面板。RPC: ' + String(error));
}
bus.publishPublic('jlc-ngspice-waveform:netlist', __CLI__.args);
return { submitted: true };
