# Arquivos da validação 0.9.18

Comparação local com `22db218`. 115 arquivos rastreados alterados e 121 novos. Exclui dados ignorados de execução. Linhas físicas incluem comentários e linhas vazias.

## Os 67 excessos originais

| Caminho original | Antes | Depois |
|---|---:|---:|
| `addons/forge3d/post_import_materials.gd` | 501 | 356 |
| `addons/forge3d/post_import_rig.gd` | 759 | 469 |
| `blender/autorig_anim_sockets.py` | 609 | 396 |
| `blender/autorig_pose_natural.py` | 552 | 274 |
| `blender/bake_pbr_config.py` | 739 | 363 |
| `blender/bake_pbr_exec.py` | 617 | 495 |
| `blender/bake_pbr_nativo_back.py` | 590 | 355 |
| `blender/extrude_2d.py` | 1235 | 390 |
| `blender/modular_armor.py` | 3168 | 499 |
| `blender/postprocess_bruto.py` | 711 | 499 |
| `blender/postprocess_canon.py` | 566 | 310 |
| `blender/postprocess_export_pipe.py` | 559 | 309 |
| `blender/postprocess_normals_uv.py` | 621 | 483 |
| `blender/postprocess_repair.py` | 1260 | 330 |
| `blender/postprocess_scene.py` | 545 | 467 |
| `blender/postprocess_uv_boost.py` | 554 | 467 |
| `blender/smart_fit_contato.py` | 884 | 489 |
| `src/forge3d/cli/handlers_export.py` | 628 | 367 |
| `src/forge3d/providers/blocky.py` | 553 | 363 |
| `src/forge3d/providers/mesh_i23d.py` | 548 | 395 |
| `src/forge3d/providers/mesh_trellis.py` | 960 | 486 |
| `src/forge3d/publish.py` | 544 | 470 |
| `src/forge3d/rbx_anim.py` | 762 | 445 |
| `src/forge3d/vault.py` | 1188 | 471 |
| `src/forge3d/verify.py` | 502 | 448 |
| `tests/e2e/_helpers_scenarios.py` | 562 | 416 |
| `tests/e2e/_helpers_visual3d.py` | 501 | 291 |
| `tests/test_autorig_geodesico.py` | 517 | 263 |
| `tests/test_cloud_connectors.py` | 1038 | 356 |
| `tests/test_concept.py` | 675 | 292 |
| `tests/test_extrude_e_uv_proj.py` | 515 | 320 |
| `tests/test_mocap_fase0_blender.py` | 779 | 437 |
| `tests/test_mocap_fase0_contratos.py` | 1492 | 446 |
| `tests/test_modular_armor.py` | 865 | 328 |
| `tests/test_p0_p1_skills_qc.py` | 564 | 453 |
| `tests/test_pbr_zonas_roblox_v09.py` | 523 | 361 |
| `tests/test_pose_guard_delight.py` | 996 | 325 |
| `tests/test_qc_g12_g14.py` | 520 | 230 |
| `tests/test_red_r5_qc.py` | 515 | 465 |
| `tests/test_rojo_assets.py` | 662 | 336 |
| `tests/test_seguranca_e_qc.py` | 829 | 411 |
| `tests/test_smart_fit_armadura.py` | 984 | 391 |
| `tests/test_smart_fit_elmo.py` | 529 | 358 |
| `tests/test_spec_v6_g11.py` | 751 | 342 |
| `tests/test_torso_decimate_front_feather_sss.py` | 1435 | 375 |
| `tests/test_trellis2_local.py` | 501 | 368 |
| `tests/test_upload.py` | 620 | 305 |
| `tests/test_v0912_godot_fixes.py` | 524 | 358 |
| `tests/test_v0912_roblox_parity.py` | 501 | 289 |
| `tests/test_v0914_roblox_npc_fixes.py` | 994 | 287 |
| `tests/test_v0916_axis_voxel_hair_cutout_fixes.py` | 1252 | 413 |
| `tests/test_v0916_face_4dof_and_normal_weld_fixes.py` | 1081 | 495 |
| `tests/test_v0916_lyra_split_fixes.py` | 610 | 426 |
| `tests/test_v0916_p2.py` | 553 | 316 |
| `tests/test_v0916_wave_a.py` | 564 | 399 |
| `tests/test_v0916_wave_b.py` | 516 | 318 |
| `tests/test_v0917_multipart_promo_blender.py` | 782 | 430 |
| `tests/test_v099_def06_g16.py` | 675 | 458 |
| `tests/test_verify_only.py` | 617 | 368 |
| `tools/bench_i23d.py` | 657 | 468 |
| `tools/cutout_clean.py` | 699 | 352 |
| `tools/i23d_infer.py` | 547 | 432 |
| `tools/kitbash_composer.py` | 650 | 298 |
| `tools/pose_guard.py` | 629 | 422 |
| `tools/trellis2_infer.py` | 1047 | 470 |
| `tools/trellis2_optim.py` | 965 | 424 |
| `tools/vault_sync_cc0.py` | 647 | 495 |

## Demais arquivos alterados

- `.github/workflows/ci.yml`
- `AGENTS.md`
- `CONTINUAR.md`
- `DECISOES.md`
- `INVARIANTES.md`
- `MAPA.md`
- `README.md`
- `blender/autorig_const.py`
- `blender/autorig_grafo.py`
- `blender/smart_fit_botas.py`
- `blender/smart_fit_luvas.py`
- `blender/smart_fit_luvas_casca.py`
- `docs/contratos.md`
- `pyproject.toml`
- `src/forge3d/__init__.py`
- `src/forge3d/cli/comandos.py`
- `src/forge3d/cli/parsers.py`
- `src/forge3d/config.py`
- `src/forge3d/doctor.py`
- `src/forge3d/gc.py`
- `src/forge3d/index.py`
- `src/forge3d/locks.py`
- `src/forge3d/pipeline.py`
- `src/forge3d/pipeline_item.py`
- `src/forge3d/pipeline_overlap.py`
- `src/forge3d/pipeline_report.py`
- `src/forge3d/post.py`
- `src/forge3d/providers/__init__.py`
- `src/forge3d/qc_cena.py`
- `src/forge3d/qc_midia.py`
- `src/forge3d/sync.py`
- `src/forge3d/ui/catalog.py`
- `src/forge3d/ui_web/app.js`
- `src/forge3d/ui_web/index.html`
- `src/forge3d/verify_g11.py`
- `tests/conftest.py`
- `tests/test_atomico.py`
- `tests/test_f27_silent_except.py`
- `tests/test_gc.py`
- `tests/test_godot_addon_anim_loop.py`
- `tests/test_medir_draw_calls_godot.py`
- `tests/test_onda9_throughput_release.py`
- `tests/test_v0917_multipart_promo.py`
- `tools/ci.sh`
- `tools/ci_dist.sh`
- `tools/ci_verify.sh`
- `tools/godot_draw_calls_bench.gd`
- `tools/medir_draw_calls_godot.py`

## Arquivos novos

- `addons/forge3d/post_import_sockets.gd`
- `addons/forge3d/post_import_textures.gd`
- `blender/armor_acessorios.py`
- `blender/armor_escudo.py`
- `blender/armor_estilo.py`
- `blender/armor_finalizacao.py`
- `blender/armor_manifold.py`
- `blender/armor_materiais.py`
- `blender/armor_mochila_capa.py`
- `blender/armor_primitivas.py`
- `blender/armor_socket.py`
- `blender/armor_texturas.py`
- `blender/armor_transferencia.py`
- `blender/armor_uv.py`
- `blender/autorig_pose_calculo.py`
- `blender/autorig_sockets.py`
- `blender/bake_pbr_alpha.py`
- `blender/bake_pbr_buffers.py`
- `blender/bake_pbr_cascas.py`
- `blender/bake_pbr_preparo.py`
- `blender/extrude_contorno.py`
- `blender/extrude_mascara.py`
- `blender/extrude_solido.py`
- `blender/postprocess_arquivos.py`
- `blender/postprocess_frente_ncc.py`
- `blender/postprocess_normais.py`
- `blender/postprocess_preparo_bruto.py`
- `blender/postprocess_protecao.py`
- `blender/postprocess_topologia.py`
- `blender/postprocess_uv_overlap.py`
- `blender/postprocess_vazados.py`
- `blender/postprocess_vistas.py`
- `blender/postprocess_voxel.py`
- `blender/smart_fit_corpo.py`
- `blender/smart_fit_luvas_refino.py`
- `blender/smart_fit_topologia.py`
- `docs/validacao-0.9.18-arquivos.md`
- `docs/validacao-0.9.18.md`
- `src/forge3d/cli/handlers_mocap.py`
- `src/forge3d/providers/blocky_templates.py`
- `src/forge3d/providers/mesh_imagens.py`
- `src/forge3d/providers/trellis_cache.py`
- `src/forge3d/providers/trellis_entrada.py`
- `src/forge3d/providers/trellis_opcoes.py`
- `src/forge3d/publicacao.py`
- `src/forge3d/rbx_sequencia.py`
- `src/forge3d/recursos.py`
- `src/forge3d/ui/documentos_run.py`
- `src/forge3d/vault_fixtures.py`
- `src/forge3d/vault_licencas.py`
- `src/forge3d/verify_contract.py`
- `tests/_mocap_batch.py`
- `tests/_mocap_bvh.py`
- `tests/_mocap_glb.py`
- `tests/_npc_batch.py`
- `tests/_npc_geometria.py`
- `tests/_npc_skin.py`
- `tests/e2e/_helpers_exec.py`
- `tests/e2e/_helpers_texturas.py`
- `tests/e2e/_shim_imagens.py`
- `tests/e2e/_shim_trellis_cena.py`
- `tests/test_armor_pipeline.py`
- `tests/test_armor_rig_e_materiais.py`
- `tests/test_autorig_isolamento.py`
- `tests/test_cloud_concept_preflight.py`
- `tests/test_cloud_mesh_e_qa.py`
- `tests/test_concept_prompt_e_inferencia.py`
- `tests/test_integridade_18.py`
- `tests/test_limite_codigo.py`
- `tests/test_mocap_bvh_filtros.py`
- `tests/test_mocap_gates.py`
- `tests/test_mocap_r15.py`
- `tests/test_operacao_18.py`
- `tests/test_pbr_bake_e_critico.py`
- `tests/test_pose_guard_inferencia.py`
- `tests/test_pose_guard_rotas.py`
- `tests/test_qc_malhas.py`
- `tests/test_qc_orientacao_rig.py`
- `tests/test_r15_validacao_glb.py`
- `tests/test_recuperacao_18.py`
- `tests/test_red_r5_governanca.py`
- `tests/test_rojo_upload.py`
- `tests/test_smart_fit_armor_blender.py`
- `tests/test_smart_fit_cuirass.py`
- `tests/test_smart_fit_elmo_contrato.py`
- `tests/test_spec_v6_gates.py`
- `tests/test_torso_budget.py`
- `tests/test_torso_feather.py`
- `tests/test_torso_glb.py`
- `tests/test_torso_godot.py`
- `tests/test_torso_sss.py`
- `tests/test_trellis2_cli_canon.py`
- `tests/test_upload_embutidas.py`
- `tests/test_uv_camera_e_decimacao.py`
- `tests/test_v0912_marcha.py`
- `tests/test_v0912_r15_gates.py`
- `tests/test_v0916_blend_vistas.py`
- `tests/test_v0916_cutout.py`
- `tests/test_v0916_hair.py`
- `tests/test_v0916_lyra_cutout.py`
- `tests/test_v0916_memoria.py`
- `tests/test_v0916_montaria.py`
- `tests/test_v0916_multiview.py`
- `tests/test_v0916_registro_rosto.py`
- `tests/test_v0916_vistas.py`
- `tests/test_v0917_kitbash_projecao.py`
- `tests/test_v099_skinning_g16.py`
- `tests/test_verify_orientacao.py`
- `tests/test_vram_estimador.py`
- `tools/bench_metricas.py`
- `tools/check_linhas.py`
- `tools/cutout_buracos.py`
- `tools/i23d_alpha.py`
- `tools/kitbash_worker.py`
- `tools/pose_silhueta.py`
- `tools/trellis2_cli.py`
- `tools/trellis2_export.py`
- `tools/trellis2_kernels.py`
- `tools/trellis2_multiview.py`
- `tools/trellis2_profiler.py`
- `tools/vault_revolucao.py`
