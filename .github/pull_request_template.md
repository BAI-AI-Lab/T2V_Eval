## 改了什么


## 在服务器上怎么验证的
<!-- 例如：deploy/install.sh --check、自检脚本的输出、网页上实际跑了哪个问题 -->


## 检查
- [ ] 没有密码、token、服务器地址（服务器专用的设置放在服务器的 `/etc/t2v_eval.env`）
- [ ] 改了补丁或升级了上游版本：`scripts/check_patches.sh` 通过
- [ ] 部署：`sudo deploy/install.sh --check` 列出的改动和预期一致
