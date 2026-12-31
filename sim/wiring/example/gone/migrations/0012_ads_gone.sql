-- 拆掉站内广告。还有别的块的外键、视图指着它的表，这里会当场报错，先去改那几处
call library.drop_metric('ads_spent');
drop table ads.plans;
drop schema ads;
