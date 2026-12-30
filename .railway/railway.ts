// The Railway project. Read values.ts for what each service is; docs/deployment.md for how to apply.
import { defineRailway, image, preserve, project, service, volume } from 'railway/iac';
import { inputs, SECRET, stack } from './values.ts';

export default defineRailway((ctx) => {
  const environment = ctx.environment === 'production' ? 'production' : 'staging';
  const resources = Object.entries(stack(environment, inputs(process.env))).flatMap(([name, values]) => {
    const data = values.volume ? volume(`${name}-data`, { region: 'asia-southeast1-eqsg3a', sizeMB: 512 }) : undefined;
    const env = Object.fromEntries(Object.entries(values.env).map(([key, value]) => [key, value === SECRET ? preserve() : value]));
    const made = service(name, {
      source: image(values.image),
      env,
      ...(values.start ? { start: values.start } : {}),
      ...(values.healthcheck ? { healthcheck: values.healthcheck, healthcheckTimeout: 60 } : {}),
      ...(values.domain ? { domains: [values.domain] } : {}),
      replicas: { 'asia-southeast1-eqsg3a': 1 },
      ...(data && values.volume ? { volumeMounts: { [values.volume]: data } } : {}),
    });
    return data ? [data, made] : [made];
  });
  return project('cv-optimizer', { resources });
});
