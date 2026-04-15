Run the server_sep_10.py file 
on the other 
inside the npucam environment, run the 
coap_client_sep_10.out 
it sends the coap data successfully 



on npu cam I was able to send the coap data. 
with 
./coap_client_260107 192.168.0.241


I can see the bounding boxes with this version on 4 classes.

then you can run 
python server_dec_4_rcvd_I_sent.py

and then run coap_client_260107 192.168.0.42 on the catchacam CLI

#########################################################################
I have built a small gui 
to run this first we need to run 
python safety_mode_launcher_gui.py

then after the rtsp appears

run this from the catchcam terminal 

./coap_client_260107 192.168.0.241


